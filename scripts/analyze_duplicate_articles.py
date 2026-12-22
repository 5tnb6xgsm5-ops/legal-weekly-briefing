#!/usr/bin/env python3
"""归一化重复分析：把截断 URL 补全后再分组，得出「每篇文章在库里实际有几条」。

为什么需要：
    坏条目的 URL 是截断的，直接按 URL 分组会把它与同一篇文章的正常条目**分到不同组**，
    于是"重复"被漏报。必须先用完整 URL 映射把截断 sn 补全，再归一化，才能看穿
    「1 篇正常条目 + N 条坏条目 + M 条补全后重入」的真实冗余。

用法：
    python3 analyze_duplicate_articles.py <audit.json> <url_map.json> [--out report.json]
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from url_guard import check_url  # noqa: E402


def parse_wx(url):
    if not url or 'mp.weixin.qq.com' not in url:
        return None
    g = {}
    for k in ('__biz', 'mid', 'idx', 'sn'):
        m = re.search(rf'{k}=([^&#\s]+)', url)
        if not m:
            return None
        g[k] = m.group(1)
    return g['__biz'], g['mid'], g['idx'], g['sn']


def canonical(url, full_map):
    """返回归一化键；截断 URL 用映射补全后再归一化。"""
    p = parse_wx(url or '')
    if not p:
        return ('raw', url or '(空)')
    biz, mid, idx, sn = p
    if len(sn) != 32:
        full = full_map.get(f'{biz}|{mid}|{idx}')
        if full and full.startswith(sn):
            sn = full
        else:
            return ('broken-unknown', f'{biz}|{mid}|{idx}|{sn}')
    return ('wx', f'{biz}|{mid}|{idx}|{sn}')


def main():
    ap = argparse.ArgumentParser(description="归一化重复分析：补全截断 URL 后按文章分组")
    ap.add_argument("audit", help="audit_kb_entries.py 产出的审计 JSON")
    ap.add_argument("url_map", help="截断链接到完整 URL 的映射 JSON")
    ap.add_argument("--out", default="dup_analysis.json", help="输出报告路径（默认当前目录 dup_analysis.json）")
    args = ap.parse_args()
    audit = json.loads(Path(args.audit).read_text(encoding="utf-8"))
    full_map = json.loads(Path(args.url_map).read_text(encoding="utf-8"))
    out_path = args.out

    # 汇总：broken + 正常取回的条目（audit 的 broken 是 retrieved 的子集）
    items = []
    for b in audit.get("broken") or []:
        items.append({**b, "is_broken": True})
    broken_ids = {b["media_id"] for b in audit.get("broken") or []}
    for r in audit.get("retrieved") or []:
        if r["media_id"] not in broken_ids:
            items.append({**r, "is_broken": False})

    # audit 可能不含 retrieved 列表，则从缓存补
    if not audit.get("retrieved"):
        print("⚠️  audit 未含 retrieved 列表，仅按 broken 项分析")
        sys.exit(2)

    groups = defaultdict(list)
    for it in items:
        groups[canonical(it.get("url"), full_map)].append(it)

    multi = {k: v for k, v in groups.items() if len(v) > 1}
    report = []
    for k, v in sorted(multi.items(), key=lambda x: -len(x[1])):
        broken_n = sum(1 for x in v if x["is_broken"])
        report.append({
            "key": k,
            "count": len(v),
            "broken_count": broken_n,
            "title": next((x["title"] for x in v if not x["is_broken"]),
                          v[0].get("title", "")),
            "path": v[0].get("path", ""),
            "items": [{"media_id": x["media_id"], "is_broken": x["is_broken"],
                       "url": x.get("url")} for x in v],
        })

    Path(out_path).write_text(json.dumps(report, ensure_ascii=False, indent=2),
                              encoding="utf-8")

    print(f"全库条目：{len(items)}   归一化后唯一文章：{len(groups)}")
    print(f"🔁 一篇文章多条：{len(report)} 组，"
          f"冗余 {sum(r['count'] - 1 for r in report)} 条\n")
    for r in report:
        tag = f"（其中坏条目 {r['broken_count']}）" if r["broken_count"] else ""
        print(f"  × {r['count']} [{r['path'].strip('/').split('/')[-1]}] "
              f"{r['title'][:50]}{tag}")
    print(f"\n明细：{out_path}")


if __name__ == "__main__":
    main()
