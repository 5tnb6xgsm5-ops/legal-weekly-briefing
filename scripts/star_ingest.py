#!/usr/bin/env python3
"""周报加星入账（star rating ingest）

把周报页面导出的加星清单（assets/data/stars/inbox/star_<date>.json）
写入事件流、批次统计、训练集评分。设计见 references/star-rating-design.md。

用法:
    python3 scripts/star_ingest.py                     # 处理 inbox 下全部 star_*.json
    python3 scripts/star_ingest.py --file <path.json>  # 处理单个文件
    python3 scripts/star_ingest.py --dry-run           # 只打印，不写文件
    python3 scripts/star_ingest.py --allow-empty       # 允许把某期加星清空（k=0）

规则（v1）:
  - 只对当期精选区开放；清单里的 URL 必须是当期精选条目，否则拒收并列原因
  - k = 当期加星数，n = 当期精选条数；k/n > max_star_rate → 信号失效，不调分
  - valid 时 boundary = 当期精选原分降序第 k 位
  - 加星条目：score = base + alpha*(boundary-base)（base<boundary 时），封顶 score_ceiling
  - 只升不降；未加星条目不动
  - 幂等：event_id 去重；训练集分数从 base_score 重算，不叠加
  - 空清单默认拒绝（防误触清空）；确需清空加 --allow-empty
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
BASE = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

from config_loader import find_config, load_config  # noqa: E402

STARS_DIR = BASE / "assets" / "data" / "stars"
INBOX_DIR = STARS_DIR / "inbox"
ARCHIVE_DIR = INBOX_DIR / "archive"
REPORTS_DIR = STARS_DIR / "reports"
EVENTS_PATH = STARS_DIR / "star_events.jsonl"
STATE_PATH = STARS_DIR / "star_state.json"
STATS_PATH = STARS_DIR / "batch_stats.jsonl"
TRAINING_PATH = BASE / "assets" / "data" / "scoring-training.jsonl"

DEFAULTS = {
    "enabled": True, "scope": "featured", "max_star_rate": 0.50,
    "anchor_alpha": 1.0, "score_ceiling": 10.0,
    "min_star_samples": 10, "min_issues": 3,
}


def star_settings() -> dict:
    try:
        p = find_config([BASE / "assets" / "config", SCRIPTS / "config"], "settings")
        cfg = load_config(p) if p else {}
        s = dict(DEFAULTS)
        s.update(cfg.get("star") or {})
        return s
    except Exception:
        return dict(DEFAULTS)


def url_key(url: str) -> str:
    """文章身份键（与 ima_importer.article_key 同规则）。"""
    m = re.match(r'.*mp\.weixin\.qq\.com.*[?&]__biz=([^&#]+).*[?&]mid=([^&#]+).*[?&]idx=([^&#]+)',
                 url or '')
    if m:
        return 'wx|%s|%s|%s' % (m.group(1), m.group(2), m.group(3))
    return 'raw|' + (url or '').split('#')[0].rstrip('/')


def norm_title(t: str) -> str:
    return re.sub(r'[\s|｜]', '', t or '')


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')


def event_id(date_str: str, ukey: str, action: str, seq: int = 0) -> str:
    """事件 ID = date|url_key|action|seq。seq 是该 (期, 条目) 已有事件数——
    否则 star→unstar→star 的第二次 star 会与第一次同 ID，被幂等逻辑误判为重复。"""
    return hashlib.sha1(f"{date_str}|{ukey}|{action}|{seq}".encode('utf-8')).hexdigest()[:12]


def ensure_dirs():
    for d in (STARS_DIR, INBOX_DIR, ARCHIVE_DIR, REPORTS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def read_jsonl(path: Path) -> list:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def write_jsonl(path: Path, rows: list):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + ('\n' if rows else ''),
                    encoding='utf-8')


def issue_md_path(date_str: str):
    for p in (SCRIPTS / f"周报_{date_str}.md", SCRIPTS / "archive" / f"周报_{date_str}.md"):
        if p.exists():
            return p
    return None


def parse_issue_md(path) -> list:
    """解析周报 MD 的条目（score/title/url/radar）。radar=雷达区（不参与加星）。"""
    entries = []
    cur = None
    radar = False
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        if line.startswith('## '):
            if cur:
                entries.append(cur)
                cur = None
            radar = ('雷达' in line) or ('其他领域' in line)
            continue
        m = re.match(r'^### 【([0-9.]+)】(.*)$', line)
        if m:
            if cur:
                entries.append(cur)
            cur = {"score": float(m.group(1)), "title": m.group(2).strip(),
                   "url": "", "radar": radar}
            continue
        if cur is not None and line.strip().startswith('🔗'):
            cur["url"] = line.split('🔗', 1)[1].strip()
    if cur:
        entries.append(cur)
    return entries


def state_for_date(events: list, date_str: str) -> dict:
    """按事件流重放，返回该期当前有效星（url_key -> 条目）。"""
    st = {}
    for e in events:
        if e.get('date') != date_str:
            continue
        uk = e.get('url_key', '')
        if not uk:
            continue
        if e.get('action') == 'star':
            st[uk] = {"url": e.get('url', ''), "title": e.get('title', ''),
                      "score_at_issue": e.get('score_at_issue'),
                      "category": e.get('category', '')}
        elif e.get('action') == 'unstar':
            st.pop(uk, None)
    return st


def _reset_row(r: dict):
    """把训练集行恢复到加星前的原始状态（若曾被加星）。"""
    if 'base_score' in r:
        r['score'] = r['base_score']
        del r['base_score']
    for f in ('star', 'star_date', 'star_bonus', 'star_batch_k'):
        r.pop(f, None)
    if isinstance(r.get('scoring_note'), str):
        r['scoring_note'] = re.sub(r'\s*\+用户加星\([^)]*\)', '', r['scoring_note']).strip()


def update_training(date_str: str, featured: list, active: dict, valid: bool,
                    boundary, alpha: float, ceiling: float, dry: bool = False):
    """按当前有效星重算该期训练集行。

    返回 (updated_titles, orphan_titles, bonus_map)
    - updated_titles: 实际写入了 star 字段的条目（valid 且命中训练集行）
    - orphan_titles: 加星但训练集查无此条
    - bonus_map: url_key -> 上调幅度（理论值，用当期 MD 原分计算）
    """
    if not TRAINING_PATH.exists():
        print(f"  ℹ️ 未找到训练集（{TRAINING_PATH.name}）：只记录加星事件/统计，不改分；"
              f"按 README「训练集与兴趣词表（自行添加）」添加后重跑即可上调")
        return [], [v.get('title', k) for k, v in active.items()], {}
    raw_lines = TRAINING_PATH.read_text(encoding='utf-8').splitlines()
    rows = []  # (line_idx, obj)
    for i, line in enumerate(raw_lines):
        if line.strip() and not line.lstrip().startswith('#'):
            try:
                rows.append((i, json.loads(line)))
            except json.JSONDecodeError:
                pass

    by_key = {}
    by_title = {}
    for idx, (_, r) in enumerate(rows):
        if r.get('url_key'):
            by_key.setdefault(r['url_key'], idx)
        by_title.setdefault(norm_title(r.get('title', '')), idx)

    # 该期精选条目 -> 训练集行
    issue_rows = {}   # url_key -> (rows_idx, entry)
    for e in featured:
        uk = url_key(e.get('url', ''))
        idx = by_key.get(uk)
        if idx is None:
            idx = by_title.get(norm_title(e.get('title', '')))
        if idx is not None:
            issue_rows[uk] = (idx, e)

    # 1) 先把该期全部命中行恢复原始分（处理取消加星 / k 变化 / 批次失效）
    for uk, (idx, _e) in issue_rows.items():
        r = rows[idx][1]
        _reset_row(r)
        if not r.get('url_key'):
            r['url_key'] = uk

    # 2) 再按当前有效星应用上调
    updated, orphans = [], []
    bonus_map = {}
    for uk, info in active.items():
        e = next((x for x in featured if url_key(x.get('url', '')) == uk), None)
        base = float(e['score']) if e else float(info.get('score_at_issue') or 0)
        final = base
        if valid and boundary is not None and boundary > base:
            final = min(ceiling, round(base + alpha * (boundary - base), 2))
        bonus = round(final - base, 2)
        bonus_map[uk] = bonus
        if uk not in issue_rows:
            orphans.append(info.get('title', uk))
            continue
        idx, _ = issue_rows[uk]
        r = rows[idx][1]
        r['base_score'] = base
        r['score'] = final
        r['star'] = True
        r['star_date'] = date_str
        r['star_batch_k'] = len(active)
        r['star_bonus'] = bonus
        note = r.get('scoring_note') or ''
        suffix = f" +用户加星({date_str}, k={len(active)}, {base:g}→{final:g})"
        r['scoring_note'] = (note + suffix).strip()
        updated.append(r.get('title', ''))

    if not dry:
        for idx, (line_idx, r) in enumerate(rows):
            raw_lines[line_idx] = json.dumps(r, ensure_ascii=False)
        TRAINING_PATH.write_text('\n'.join(raw_lines) + '\n', encoding='utf-8')

    return updated, orphans, bonus_map


def process_inbox(path: Path, dry: bool = False, allow_empty: bool = False) -> bool:
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    date_str = (data.get('date') or '').strip()
    if not re.match(r'^\d{4}-\d{2}-\d{2}$', date_str):
        print(f"⚠️  {path.name}: date 非法 {date_str!r} → 拒收")
        return False
    md_path = issue_md_path(date_str)
    if not md_path:
        print(f"⚠️  {path.name}: 找不到 周报_{date_str}.md → 拒收")
        return False

    cfg = star_settings()
    if not cfg.get('enabled', True):
        print(f"⚠️  {path.name}: settings.star.enabled=false，跳过加星入账")
        return True
    entries = parse_issue_md(md_path)
    featured = [e for e in entries if not e.get('radar') and e.get('url')]
    if not featured:
        print(f"⚠️  {path.name}: {md_path.name} 未解析到精选条目 → 拒收")
        return False
    by_key = {url_key(e['url']): e for e in featured}

    events = read_jsonl(EVENTS_PATH)
    state = state_for_date(events, date_str)
    stars_in = data.get('stars') or []

    if not stars_in and state and not allow_empty:
        print(f"⚠️  {path.name}: 导出为空但该期已有 {len(state)} 条星标 —— 拒绝清空"
              f"（确需清空加 --allow-empty）")
        return False

    wanted, rejected = {}, []
    for s in stars_in:
        uk = url_key(s.get('url', ''))
        if uk not in by_key and s.get('url_key'):
            uk = s['url_key']
        if uk in by_key:
            wanted[uk] = s
        else:
            rejected.append(s.get('title') or s.get('url') or '?')

    if rejected and not wanted:
        print(f"⚠️  {path.name}: 清单内 {len(rejected)} 条全部不在当期精选内 → 全部拒收，未入账")
        return False

    # 3) 生成事件（幂等：event_id 已在事件流中则跳过）
    existing_ids = {e.get('event_id') for e in events}
    new_events = []
    ts = now_iso()

    def add_event(action, uk, info):
        seq = (sum(1 for e in events if e.get('date') == date_str and e.get('url_key') == uk)
               + sum(1 for e in new_events if e.get('date') == date_str and e.get('url_key') == uk))
        eid = event_id(date_str, uk, action, seq)
        if eid in existing_ids:
            return
        existing_ids.add(eid)
        ent = by_key.get(uk, {})
        new_events.append({
            "event_id": eid, "date": date_str, "url": info.get('url') or ent.get('url', ''),
            "url_key": uk, "title": info.get('title') or ent.get('title', ''),
            "category": info.get('category', ''),
            "score_at_issue": ent.get('score') if ent else info.get('score_at_issue'),
            "action": action, "ts": ts, "source": "inbox",
        })

    for uk, s in wanted.items():
        if uk not in state:
            add_event('star', uk, s)
    for uk in list(state):
        if uk not in wanted:
            add_event('unstar', uk, state[uk])

    all_events = events + new_events
    active = state_for_date(all_events, date_str)

    # 4) 批次统计
    n = len(featured)
    k = len(active)
    rate = round(k / n, 4) if n else 0.0
    max_rate = float(cfg.get('max_star_rate', 0.5))
    valid = (k > 0) and (rate <= max_rate)
    scores_desc = sorted([e['score'] for e in featured], reverse=True)
    boundary = scores_desc[k - 1] if (valid and 1 <= k <= n) else None
    if k == 0:
        reason = "no_stars"
    elif rate > max_rate:
        reason = "star_rate_exceeded"
    else:
        reason = None

    alpha = float(cfg.get('anchor_alpha', 1.0))
    ceiling = float(cfg.get('score_ceiling', 10.0))

    updated, orphans, bonus_map = update_training(
        date_str, featured, active, valid, boundary, alpha, ceiling, dry=dry)

    stat = {
        "date": date_str, "n": n, "k": k, "star_rate": rate, "valid": valid,
        "invalid_reason": reason, "boundary": boundary,
        "anchor_alpha": alpha, "score_ceiling": ceiling,
        "scores_desc": scores_desc, "starred_keys": sorted(active.keys()),
        "bonus_map": bonus_map, "orphans": orphans, "updated_at": ts,
    }

    # 5) 落盘（dry-run 跳过）
    if not dry:
        if new_events:
            write_jsonl(EVENTS_PATH, all_events)
        # state
        try:
            state_doc = json.loads(STATE_PATH.read_text(encoding='utf-8')) if STATE_PATH.exists() else {}
        except json.JSONDecodeError:
            state_doc = {}
        state_doc[date_str] = {
            "n": n, "k": k,
            "starred": [{"url_key": uk, "title": v.get('title', ''),
                         "score_at_issue": v.get('score_at_issue'),
                         "category": v.get('category', '')} for uk, v in active.items()],
            "updated_at": ts,
        }
        STATE_PATH.write_text(json.dumps(state_doc, ensure_ascii=False, indent=2) + '\n',
                              encoding='utf-8')
        # batch_stats
        rows = [r for r in read_jsonl(STATS_PATH) if r.get('date') != date_str]
        rows.append(stat)
        rows.sort(key=lambda r: r.get('date', ''))
        write_jsonl(STATS_PATH, rows)
        # inbox 归档
        ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        dest = ARCHIVE_DIR / f"{path.stem}_{datetime.now().strftime('%H%M%S')}.json"
        path.replace(dest)

    # 6) 汇总
    action_tag = "DRY-RUN" if dry else "DONE"
    print(f"[{action_tag}] {date_str}: n={n} k={k} rate={rate} valid={valid}"
          + (f" boundary={boundary}" if boundary is not None else "")
          + (f" reason={reason}" if reason else ""))
    print(f"  事件: +{sum(1 for e in new_events if e['action']=='star')} star"
          f" / -{sum(1 for e in new_events if e['action']=='unstar')} unstar"
          f"（事件流共 {len(all_events)} 条）")
    if valid:
        print(f"  训练集上调: {len(updated)} 条" + ("（样例: " + updated[0][:36] + "）" if updated else ""))
        for uk, b in bonus_map.items():
            if b:
                print(f"    +{b}: {active.get(uk,{}).get('title','')[:40]}")
    if orphans:
        print(f"  ⚠️ 训练集查无此条（orphan，只记事件不调分）: {orphans}")
    if rejected:
        print(f"  ⚠️ 拒收（不在当期精选 12 条内）: {rejected}")
        print(f"  ⚠️ 部分拒收 → 退出码 1（已入账其余 {k} 条）")
    return not rejected


def main():
    ap = argparse.ArgumentParser(description="周报加星入账")
    ap.add_argument('--file', help="指定 star_<date>.json（默认处理 inbox 全部）")
    ap.add_argument('--dry-run', action='store_true', help="只打印，不写文件")
    ap.add_argument('--allow-empty', action='store_true', help="允许清空某期加星（k=0）")
    args = ap.parse_args()

    ensure_dirs()
    files = [Path(args.file)] if args.file else sorted(INBOX_DIR.glob('star_*.json'))
    if not files:
        print("inbox 无待处理加星清单（assets/data/stars/inbox/star_*.json）")
        return 0
    ok = True
    for f in files:
        ok = process_inbox(f, dry=args.dry_run, allow_empty=args.allow_empty) and ok
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
