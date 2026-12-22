#!/usr/bin/env python3
"""修复 IMA 知识库中因 URL 截断而入库的空壳条目。

原理：
    若模型或脚本把 URL 截断显示（如 `u[:90]`），下一轮又从这段**显示输出**里把
    截断版当完整 URL 调 import_urls，坏链接会静默入库（IMA 返回 ret_code=0）。
    截断 sn 恰是完整 sn 的**严格前缀**，故只要能从本地归档找回完整 URL，
    就能用完整链接重新入库补救。

完整 URL 来源（按优先级）：
    1. `--map` 指定的 (biz,mid,idx)→完整sn 映射（由本地归档文件抽取）
    2. 缺失时跳过并报告，绝不猜测

用法（venv python）：
    python3 repair_kb_urls.py --audit kb_audit.json --map url_complete_map.json
    python3 repair_kb_urls.py --audit ... --map ... --dry-run   # 只出方案不入库
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import requests
import yaml

CFG = Path.home() / ".config/ima"
H = {}


def _headers():
    return {
        "ima-openapi-clientid": (CFG / "client_id").read_text().strip(),
        "ima-openapi-apikey": (CFG / "api_key").read_text().strip(),
        "Content-Type": "application/json",
    }


def parse_wx(url):
    """拆出 (biz, mid, idx, sn)，非微信参数式返回 None。"""
    if not url or 'mp.weixin.qq.com' not in url:
        return None
    g = {}
    for k in ('__biz', 'mid', 'idx', 'sn'):
        m = re.search(rf'{k}=([^&#\s]+)', url)
        if not m:
            return None
        g[k] = m.group(1)
    return g['__biz'], g['mid'], g['idx'], g['sn']


def build_full_url(bad_url, full_map):
    """用映射把截断 URL 补成完整 URL。返回 (完整URL, 说明) 或 (None, 原因)。"""
    p = parse_wx(bad_url)
    if not p:
        return None, '非微信参数式 URL，无法自动补全'
    biz, mid, idx, sn = p
    key = f'{biz}|{mid}|{idx}'
    full_sn = full_map.get(key)
    if not full_sn:
        return None, f'本地归档无 {key} 的完整记录'
    if not full_sn.startswith(sn):
        return None, f'映射 sn 与截断 sn 前缀不符（{full_sn[:17]} ≠ {sn}），拒绝错配'
    return bad_url.replace(f'sn={sn}', f'sn={full_sn}'), f'{sn} → {full_sn}'


def existing_keys(audit):
    """从 audit 报告的 retrieved 列表，构建「库里已有文章」的归一化键集合。

    🔴 这一步是必需的：这些文章往往**本来就有正常条目**
    （同一期周报正常入库过），坏条目只是冗余的一条。若不先查库就补全重入，
    会把「1 正常 + 1 坏」变成「1 正常 + 1 坏 + 1 新」，**反而加剧重复**。
    正确做法：文章已在库 → 只删坏条目，不重新入库。
    """
    keys = set()
    for r in audit.get("retrieved") or []:
        p = parse_wx(r.get("url") or "")
        if p:
            keys.add(f"{p[0]}|{p[1]}|{p[2]}")
    return keys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--audit", required=True, help="audit_kb_entries.py 的报告")
    ap.add_argument("--map", required=True, help="(biz,mid,idx)→完整 sn 映射")
    ap.add_argument("--dry-run", action="store_true", help="只输出方案，不入库")
    ap.add_argument("--out", default="kb_repair_plan.json", help="输出报告路径（默认当前目录 kb_repair_plan.json）")
    args = ap.parse_args()

    global H
    H = _headers()
    kb = str(
        (yaml.safe_load(
            (Path.home() / ".config/legal-weekly/taxonomy.local.yaml").read_text(encoding="utf-8")
        ) or {}).get("knowledge_base_id") or ""
    ).strip()

    report = json.loads(Path(args.audit).read_text(encoding="utf-8"))
    full_map = json.loads(Path(args.map).read_text(encoding="utf-8"))
    broken = report.get("broken") or []
    print(f"待修坏条目：{len(broken)} 篇")

    fixable, unfixable = [], []
    have = existing_keys(report)
    skipped_in_kb = []
    for b in broken:
        full, note = build_full_url(b.get("url") or "", full_map)
        rec = {
            "old_media_id": b["media_id"],
            "title": b["title"],
            "path": b["path"],
            "parent_folder_id": b.get("parent_folder_id", ""),
            "bad_url": b.get("url"),
            "full_url": full,
            "note": note,
        }
        if full:
            # 文章已在库 → 不重新入库（否则把「1 正常 + 1 坏」变成「+1 新」，加剧重复）
            p = parse_wx(full)
            if p and f"{p[0]}|{p[1]}|{p[2]}" in have:
                rec["note"] = f"{note}；⚠️ 该文章已在库，只需删除此坏条目，不重新入库"
                rec["already_in_kb"] = True
                skipped_in_kb.append(rec)
                unfixable.append(rec)
                continue
        (fixable if full else unfixable).append(rec)
    if skipped_in_kb:
        print(f"  ⏭️  文章已在库、无需重入：{len(skipped_in_kb)} 条（只删坏条目）")

    # 去重：同一篇文章（biz|mid|idx 相同）只入库一次。
    # 起因：http/https 两条坏条目指向同一文章时，补全后会重复入库两次。
    dedup, seen = [], {}
    for f in fixable:
        p = parse_wx(f["full_url"])
        key = f"{p[0]}|{p[1]}|{p[2]}" if p else f["full_url"]
        if key in seen:
            # 记为「与已入库项重复」，只保留一条待删记录
            seen[key].setdefault("dup_old_media_ids", []).append(f["old_media_id"])
            unfixable.append({**f, "note": "同一篇文章的重复坏条目（无需单独入库）"})
            continue
        seen[key] = f
        dedup.append(f)
    if len(dedup) != len(fixable):
        print(f"  ↺ 同一文章重复坏条目：{len(fixable) - len(dedup)} 条并入待删清单，不重复入库")
    fixable = dedup

    print(f"  可补全：{len(fixable)} 篇   不可补全：{len(unfixable)} 篇")
    for u in unfixable:
        print(f"    ✗ [{u['path']}] {u['title'][:36]} — {u['note']}")

    if not fixable:
        print("\n无可补全条目（仅剩不可补全项与重复组），仍生成待删清单。")

    # 按 folder_id 分组，每批 ≤10 条
    groups = defaultdict(list)
    for f in fixable:
        groups[f["parent_folder_id"]].append(f)

    print(f"\n{'[dry-run] ' if args.dry_run else ''}重新入库完整 URL：")
    for fid, items in groups.items():
        for i in range(0, len(items), 10):
            batch = items[i:i + 10]
            print(f"\n  folder={fid}  {len(batch)} 条")
            for b in batch:
                print(f"    · {b['title'][:40]}")
                print(f"      {b['note']}")
            if args.dry_run:
                for b in batch:
                    b["new_media_id"] = "(dry-run)"
                continue
            r = requests.post("https://ima.qq.com/openapi/wiki/v1/import_urls",
                              headers=H, timeout=30,
                              json={"knowledge_base_id": kb, "folder_id": fid,
                                    "urls": [b["full_url"] for b in batch]}).json()
            if r.get("code") != 0:
                print(f"      ❌ 请求失败 code={r.get('code')} {r.get('msg')}")
                for b in batch:
                    b["new_media_id"] = None
                continue
            res = (r.get("data") or {}).get("results") or {}
            for b in batch:
                item = res.get(b["full_url"]) or {}
                rc = item.get("ret_code", -1)
                b["new_media_id"] = item.get("media_id") if rc == 0 else None
                print(f"      {'✅' if rc == 0 else '❌'} ret_code={rc} "
                      f"new={b['new_media_id']}")

    Path(args.out).write_text(json.dumps(
        {"fixable": fixable, "unfixable": unfixable,
         "duplicates": report.get("duplicates") or []}, ensure_ascii=False, indent=2
    ), encoding="utf-8")

    # 人可读的待删清单（API 无删除接口，需网页端手删）
    md = Path(str(args.out).replace('.json', '') + '_teardown.md')
    dupes = report.get("duplicates") or []
    lines = [
        "# IMA 坏条目 / 重复条目待删清单", "",
        f"生成时间：{__import__('datetime').datetime.now():%Y-%m-%d %H:%M}",
        f"- 坏条目 **{len(fixable) + len(unfixable)}** 篇",
        f"- 重复入库 **{len(dupes)}** 组（多出 {sum(len(d['items']) - 1 for d in dupes)} 篇）",
        "",
        "> **API 无删除能力**（官方 OpenAPI 未提供删除接口），",
        "> 请在 IMA 网页端逐条删除。", "",
        "> 坏条目判据：标题就是那串截断 URL（抓取失败时标题不会被真实标题覆盖），",
        "> 在客户端列表里表现为「标题是一串网址」，按此即可定位。", "",
    ]
    for label, items in (("坏条目 · 可补全（已用完整 URL 重新入库，删除旧空壳）", fixable),
                         ("坏条目 · 不可补全（无真实来源，直接删除）", unfixable)):
        if not items:
            continue
        lines += [f"## {label}", "", "| # | 标题（坏条目即截断 URL） | 所在文件夹 | 备注 |",
                  "|---|-------------------------|-----------|------|"]
        for i, it in enumerate(items, 1):
            folder = it.get("path", "").strip("/").split("/")[-1] or "根目录"
            lines.append(f"| {i} | `{it.get('title', '')[:60]}` | {folder} | "
                         f"{it.get('note', '')} |")
        lines.append("")
    if dupes:
        lines += ["## 重复入库（同一文章多条，保留一条删其余）", "",
                  "| # | 标题 | 所在文件夹 | 重复数 |", "|---|------|-----------|-------|"]
        for i, d in enumerate(dupes, 1):
            it = d["items"][0]
            folder = it.get("path", "").strip("/").split("/")[-1] or "根目录"
            lines.append(f"| {i} | {it.get('title', '')[:56]} | {folder} | × {len(d['items'])} |")
        lines.append("")
    md.write_text("\n".join(lines), encoding="utf-8")
    print(f"待删清单（网页端手删用）：{md}")

    ok = sum(1 for f in fixable if f.get("new_media_id"))
    print(f"\n{'='*60}")
    if args.dry_run:
        print(f"[dry-run] 方案已生成：{len(fixable)} 篇可补全，未调用入库接口。")
        print(f"   去掉 --dry-run 即执行入库。清单：{args.out}")
        return 0
    print(f"重新入库成功：{ok}/{len(fixable)}")
    print(f"⚠️  旧空壳条目仍在库中，API 无删除接口，需网页端手删。清单：{args.out}")
    print("   建议：先跑 move_knowledge 把旧条目集中到「待删除」文件夹，再一次性手删。")
    return 0 if ok == len(fixable) else 1


if __name__ == "__main__":
    sys.exit(main())
