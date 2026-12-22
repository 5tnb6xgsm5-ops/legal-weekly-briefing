#!/usr/bin/env python3
"""周报加星评价统计分析（star_analyze）

样本达标（settings.star: min_star_samples / min_issues）后，对比同期加星 vs 未加星条目，
输出特征偏差/分位/分布报告，供使用者判断是否校准 anchor_alpha 等参数。
设计见 references/star-rating-design.md。

用法:
    python3 scripts/star_analyze.py            # 未达标只提示（exit 0，不产报告）
    python3 scripts/star_analyze.py --force    # 未达标也出报告（标注样本不足）
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from star_ingest import (  # noqa: E402
    star_settings, read_jsonl, parse_issue_md, issue_md_path, url_key,
    STATS_PATH, REPORTS_DIR, TRAINING_PATH,
)


def _load_training_index():
    rows = []
    if not TRAINING_PATH.exists():
        return rows, {}, {}
    for line in TRAINING_PATH.read_text(encoding='utf-8').splitlines():
        if line.strip() and not line.lstrip().startswith('#'):
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    by_key, by_title = {}, {}
    for r in rows:
        if r.get('url_key'):
            by_key.setdefault(r['url_key'], r)
    import re
    def nt(s): return re.sub(r'[\s|｜]', '', s or '')
    for r in rows:
        by_title.setdefault(nt(r.get('title', '')), r)
    return rows, by_key, by_title


def _rank_percentile(score, scores_desc):
    """原分在该期精选中的分位（1.0=最高，0=最低）。同分按最前面算。"""
    n = len(scores_desc)
    if n <= 1:
        return 1.0
    rank = 1 + sum(1 for s in scores_desc if s > score + 1e-9)
    return round(1.0 - (rank - 1) / (n - 1), 3)


def analyze(force: bool = False) -> int:
    cfg = star_settings()
    min_samples = int(cfg.get('min_star_samples', 10))
    min_issues = int(cfg.get('min_issues', 3))

    stats_rows = read_jsonl(STATS_PATH)
    valid_rows = [r for r in stats_rows if r.get('valid') and r.get('k', 0) > 0]
    samples = sum(int(r.get('k', 0)) for r in valid_rows)
    issues = len(valid_rows)

    print(f"有效加星期数={issues}（阈值 {min_issues}） 有效星标样本={samples}（阈值 {min_samples}）")
    if not force and (samples < min_samples or issues < min_issues):
        print(f"样本不足（{samples}/{min_samples} 条, {issues}/{min_issues} 期）→ 跳过分析。"
              "继续采集；达标后再跑本脚本。")
        return 0

    _, train_by_key, train_by_title = _load_training_index()

    def nt(s):
        import re
        return re.sub(r'[\s|｜]', '', s or '')

    def lookup_train(uk, title):
        return train_by_key.get(uk) or train_by_title.get(nt(title)) or {}

    batch_lines = []
    star_orig_scores, other_orig_scores, star_percentiles = [], [], []
    feat_star = defaultdict(list)
    feat_other = defaultdict(list)
    cat_counter, src_counter = Counter(), Counter()
    single_star_ps = []

    for r in valid_rows:
        date = r['date']
        md = issue_md_path(date)
        if not md:
            print(f"⚠️ 跳过 {date}: 找不到周报 MD")
            continue
        entries = [e for e in parse_issue_md(md) if not e.get('radar') and e.get('url')]
        scores_desc = sorted([e['score'] for e in entries], reverse=True)
        emap = {url_key(e['url']): e for e in entries}
        starred = [k for k in r.get('starred_keys', []) if k in emap]
        s_scores = [emap[k]['score'] for k in starred]
        o_scores = [e['score'] for k, e in emap.items() if k not in starred]
        ps = [_rank_percentile(emap[k]['score'], scores_desc) for k in starred]
        star_orig_scores += s_scores
        other_orig_scores += o_scores
        star_percentiles += ps
        if int(r.get('k', 0)) == 1:
            single_star_ps += ps

        for k, e in emap.items():
            tr = lookup_train(k, e['title'])
            feats = tr.get('features') or {}
            tgt = feat_star if k in starred else feat_other
            for dim, val in feats.items():
                if isinstance(val, (int, float)):
                    tgt[dim].append(float(val))
            if k in starred:
                cat_counter[tr.get('category', '?')] += 1
                src_counter[tr.get('source', '?')] += 1

        avg_s = round(sum(s_scores) / len(s_scores), 2) if s_scores else 0
        avg_o = round(sum(o_scores) / len(o_scores), 2) if o_scores else 0
        batch_lines.append(
            f"| {date} | {r.get('n')} | {r.get('k')} | {r.get('star_rate')} | "
            f"{avg_s} | {avg_o} | {round(avg_s - avg_o, 2)} | "
            f"{(round(sum(ps)/len(ps), 3) if ps else '-')} |")

    def mean(xs):
        return round(sum(xs) / len(xs), 3) if xs else None

    avg_star = mean(star_orig_scores)
    avg_other = mean(other_orig_scores)
    avg_pct = mean(star_percentiles)

    today = datetime.now().strftime('%Y%m%d')
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report_path = REPORTS_DIR / f"star_analysis_{today}.md"

    lines = []
    lines.append(f"# 周报加星评价分析报告 {datetime.now().strftime('%Y-%m-%d')}")
    lines.append("")
    lines.append(f"> 样本：有效加星期数 **{issues}** 期 / 有效星标 **{samples}** 条"
                 f"（阈值 {min_issues} 期 / {min_samples} 条）。设计见 star-rating-design.md。")
    lines.append("")
    lines.append("## 1 批次统计（仅有效批次）")
    lines.append("")
    lines.append("| 期号 | n | k | 加星率 | ⭐平均原分 | 非⭐平均原分 | 分差 | ⭐平均原分分位 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    lines += batch_lines
    lines.append("")
    lines.append("## 2 同批对照汇总")
    lines.append("")
    lines.append(f"- 加星条目平均原分：**{avg_star}**；未加星：{avg_other}；差 {round((avg_star or 0) - (avg_other or 0), 2)}")
    lines.append(f"- 加星条目在本期精选的**原分平均分位：{avg_pct}**（1.0=最高，0=最低）")
    if single_star_ps:
        lines.append(f"- 单星批次（k=1）星标原分分位：{mean(single_star_ps)}")
    lines.append("")
    lines.append("## 3 特征对比（组均值；法律维度 1=最优，AI 维度 1=最优）")
    lines.append("")
    lines.append("| 维度 | ⭐均值 | 非⭐均值 | 差(⭐−非⭐) | 解读 |")
    lines.append("|---|---|---|---|---|")
    for dim in sorted(set(list(feat_star.keys()) + list(feat_other.keys()))):
        ms, mo = mean(feat_star.get(dim, [])), mean(feat_other.get(dim, []))
        if ms is None or mo is None:
            continue
        diff = round(ms - mo, 3)
        if abs(diff) < 0.05:
            read = "无显著差异"
        elif dim == 'jurisdictional_proximity':
            read = "星标更偏本地" if diff > 0 else "星标偏非本地"
        else:
            read = "星标该维更优（分更低=更好）" if diff < 0 else "星标该维更弱"
        lines.append(f"| {dim} | {ms} | {mo} | {diff} | {read} |")
    lines.append("")
    lines.append("## 4 分布")
    lines.append("")
    lines.append(f"- 类别：{dict(cat_counter)}")
    lines.append(f"- 来源通道：{dict(src_counter)}")
    lines.append("")
    lines.append("## 5 结论与参数建议")
    lines.append("")
    if avg_pct is not None and avg_pct < 0.5:
        lines.append(f"- 星标原分平均分位 {avg_pct} < 0.5：评分系统性低估了用户认可的文章，"
                     "支持 `anchor_alpha=1.0` 的全对齐上调（当前设置）。")
    elif avg_pct is not None:
        lines.append(f"- 星标原分平均分位 {avg_pct} ≥ 0.5：星标条目本来就在前列，"
                     "可考虑降 `anchor_alpha` 至 0.5（更保守）。当前设置 1.0。")
    lines.append("- 是否调整 anchor_alpha / max_star_rate / 评分上限，以及是否启用特征权重再校准，"
                 "由使用者结合实际样本自行决定。本报告只给证据，不自动改参数。")
    lines.append("")
    lines.append(f"_生成：{datetime.now().isoformat(timespec='seconds')} · scripts/star_analyze.py_")
    report_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')

    print(f"报告已生成: {report_path}")
    print(f"加星平均原分 {avg_star} vs 非加星 {avg_other}；星标平均原分分位 {avg_pct}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="周报加星评价统计分析")
    ap.add_argument('--force', action='store_true', help="样本未达标也强制出报告（标注）")
    args = ap.parse_args()
    return analyze(force=args.force)


if __name__ == '__main__':
    sys.exit(main())
