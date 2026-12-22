#!/usr/bin/env python3
"""分类策略影响面回归：classify 仅标题 vs 标题+digest vs 两段策略。

三种策略定义：
  A = classify(title)                          ← 现状
  B = classify(title + ' ' + digest)           ← 全量并入 digest
  C = 标题命中则用标题；标题落空才用 digest 补位  ← 两段策略（零影响面）

输入：scripts/mp_articles_weread.json（由 fetch_weread_week.py 产出的抓取结果；
      公开包不含此文件，需先自行抓取）。

输出：
  1) None 率（覆盖率）
  2) A→B、A→C 的归类变更数（影响面）
  3) 变更明细（供人工判断改进 or 误伤）
"""
import argparse
import json
import sys
import collections
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ima_importer import classify

SRC = Path(__file__).resolve().parent / "mp_articles_weread.json"


def load_rows():
    """读取抓取产物 mp_articles_weread.json；缺失时给出明确提示并退出。"""
    if not SRC.exists():
        print(f"✗ 缺少 {SRC.name}：需先由抓取脚本产出 mp_articles*.json；公开包不含此文件。\n"
              f"  请先运行: python3 scripts/fetch_weread_week.py", file=sys.stderr)
        sys.exit(1)
    return json.loads(SRC.read_text(encoding="utf-8"))


def strat_a(title, digest):
    return classify(title)[0]


def strat_b(title, digest):
    return classify(f"{title} {digest}")[0]


def strat_c(title, digest):
    """两段策略：标题命中即返回；标题落空才用 digest 补位。"""
    p = classify(title)[0]
    if p is not None:
        return p
    return classify(f"{title} {digest}")[0]


def main():
    ap = argparse.ArgumentParser(
        description="分类策略影响面回归：classify 仅标题 vs 标题+digest vs 两段策略（需先有 mp_articles_weread.json）")
    ap.parse_args()

    rows = load_rows()
    n = len(rows)
    print(f"样本：{n} 条文章（{len({r['_source'] for r in rows})} 个公众号）\n")

    res = {"A": [], "B": [], "C": []}
    for r in rows:
        t, dg = r["title"], r.get("digest", "")
        res["A"].append(strat_a(t, dg))
        res["B"].append(strat_b(t, dg))
        res["C"].append(strat_c(t, dg))

    print("=" * 78)
    print("① 覆盖率：分类返回 None 的比例（越低越好）")
    print("=" * 78)
    for k, label in [("A", "A 仅标题（现状）      "),
                     ("B", "B 标题+digest（全量）  "),
                     ("C", "C 两段策略（补位）      ")]:
        none_n = sum(1 for v in res[k] if v is None)
        print(f"  {label}  None {none_n:>3}/{n}  = {none_n/n*100:5.1f}%")

    print()
    print("=" * 78)
    print("② 影响面：相对 A 的归类变更")
    print("=" * 78)
    for k, label in [("B", "B vs A"), ("C", "C vs A")]:
        ch = [(rows[i]["title"], res["A"][i], res[k][i]) for i in range(n) if res["A"][i] != res[k][i]]
        print(f"  {label}: 变更 {len(ch):>3} 条  = {len(ch)/n*100:5.1f}%")
        # 细分：从 None 补上 vs 改了既有归类
        fill = [c for c in ch if c[1] is None]
        swap = [c for c in ch if c[1] is not None]
        print(f"       其中：None→有值（补上）{len(fill)} 条  |  既有归类被改（潜在误伤）{len(swap)} 条")

    print()
    print("=" * 78)
    print("③ 变更明细（人工判断：改进 or 误伤）")
    print("=" * 78)
    for k, label in [("B", "B 标题+digest（全量）"), ("C", "C 两段策略")]:
        ch = [(i, rows[i]["title"], rows[i].get("digest", ""), res["A"][i], res[k][i])
              for i in range(n) if res["A"][i] != res[k][i]]
        print(f"\n--- {label}：{len(ch)} 条 ---")
        for i, t, dg, a, x in ch:
            kind = "补上" if a is None else "改类"
            print(f"  [{kind}] {a} → {x}")
            print(f"      标题: {t[:70]}")
            print(f"      digest: {dg[:88]}")


if __name__ == "__main__":
    main()
