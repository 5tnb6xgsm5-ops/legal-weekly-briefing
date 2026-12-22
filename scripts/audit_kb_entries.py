#!/usr/bin/env python3
"""全量体检 IMA 知识库条目：找出 URL 不完整（截断）与重复入库的文章。

背景：IMA 对截断 URL 会静默生成空壳条目（见 ima-pitfalls 坑 10）。
列目录接口不暴露正文状态，唯一可靠判据是逐条取 get_media_info 的 url_info.url
再校验完整性——与入库前的 url_guard 用同一套规则。

用法（venv python）：
    python3 audit_kb_entries.py <kb_tree.json> [--interval 0.5] [--out report.json]
    python3 audit_kb_entries.py <kb_tree.json> --only '法院公众号'   # 只审某前缀路径

⚠️ 必须串行 + 间隔（`--interval`，默认 0.5s）：并发请求会触发
`code=200001 请求频率超限`，此后**全量被拒**。视全库规模，全量体检通常需数十分钟。
（早期版本有 `--workers` 并发参数，已移除——并发会触发限流，见 ima-pitfalls 坑 10。）
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from url_guard import check_url  # noqa: E402

CFG = Path.home() / ".config/ima"
H = {}
API = "https://ima.qq.com/openapi/wiki/v1/get_media_info"


def _headers():
    """读取 IMA OpenAPI 凭据（仅在真正执行体检时调用，--help 不触发）。"""
    return {
        "ima-openapi-clientid": (CFG / "client_id").read_text().strip(),
        "ima-openapi-apikey": (CFG / "api_key").read_text().strip(),
        "Content-Type": "application/json",
    }


def fetch_url(doc, interval=0.5):
    """取单条目的原始 URL。返回 (doc, url, err)。

    限流说明：并发请求会触发 `code=200001 请求频率超限`，此后**全量被拒**。
    故必须串行 + 间隔；0.5s 为下限保守值（间隔越大越稳）。
    """
    import time
    import requests  # 延迟导入：仅体检时依赖（--help 不要求已安装）
    # 带频控码的重试：200001/220021/110021 均为可重试
    for attempt in range(5):
        try:
            r = requests.post(API, headers=H, json={"media_id": doc["media_id"]},
                              timeout=30).json()
        except Exception as e:
            if attempt == 4:
                return doc, None, f"{type(e).__name__}"
            time.sleep(1.0 * (attempt + 1))
            continue
        code = r.get("code")
        if code == 0:
            url = ((r.get("data") or {}).get("url_info") or {}).get("url")
            time.sleep(interval)
            return doc, url, None
        if code in (200001, 220021, 110021):     # 各类频控，退避重试
            time.sleep(2.0 * (attempt + 1))
            continue
        time.sleep(interval)
        return doc, None, f"code={code} {r.get('msg', '')[:40]}"
    return doc, None, "retry exhausted（持续频控）"


def norm_key(url):
    """去重键：只保留 __biz/mid/idx/sn，忽略 chksm/协议/尾锚点。"""
    if not url:
        return None
    parts = {}
    for k in ("__biz", "mid", "idx", "sn"):
        m = re.search(rf'{k}=([^&#]+)', url)
        if m:
            parts[k] = m.group(1)
    if len(parts) == 4:
        return "wx|" + "|".join(parts[k] for k in ("__biz", "mid", "idx", "sn"))
    return "raw|" + re.sub(r'^https?://', '', url).split('#')[0]


def main():
    global H
    ap = argparse.ArgumentParser(description="全量体检 IMA 知识库条目：URL 不完整与重复入库")
    ap.add_argument("tree", help="scan_kb_tree.py 的产出")
    ap.add_argument("--interval", type=float, default=0.5, help="请求间隔秒（防频控）")
    ap.add_argument("--only", default="", help="只审 path 以该前缀开头的文档")
    ap.add_argument("--out", default="kb_audit.json", help="输出报告路径（默认当前目录 kb_audit.json）")
    ap.add_argument("--cache", default="kb_url_cache.json", help="URL 缓存（默认当前目录），支持断点续跑")
    args = ap.parse_args()

    H = _headers()
    tree = json.loads(Path(args.tree).read_text(encoding="utf-8"))
    docs = tree["docs"]
    if args.only:
        docs = [d for d in docs if d["path"].startswith(args.only)]

    cache = {}
    cpath = Path(args.cache)
    if cpath.exists():
        cache = json.loads(cpath.read_text(encoding="utf-8"))
    todo = [d for d in docs if d["media_id"] not in cache]
    print(f"待审文档：{len(docs)} 篇（缓存命中 {len(docs)-len(todo)}，本次需查 {len(todo)}）")
    print(f"  串行 + {args.interval}s 间隔；预计 {len(todo)*args.interval/60:.1f} 分钟")

    results, errors = [], []
    # 缓存命中的直接复用
    for d in docs:
        if d["media_id"] in cache:
            v = cache[d["media_id"]]
            if v is None:
                errors.append({**d, "err": "cached-error"})
            else:
                results.append({**d, "url": v})

    import time
    t0 = time.time()
    for i, doc in enumerate(todo, 1):
        d, url, err = fetch_url(doc, args.interval)
        if err:
            errors.append({**d, "err": err})
        else:
            results.append({**d, "url": url})
            cache[d["media_id"]] = url
        if i % 50 == 0 or i == len(todo):
            el = time.time() - t0
            print(f"  ... {i}/{len(todo)}  用时 {el/60:.1f} 分钟  失败 {len(errors)}",
                  flush=True)
            cpath.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    cpath.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

    # —— 判定 1：URL 不完整 ——
    broken = []
    for r in results:
        ok, reason, hint = check_url(r["url"] or "")
        if not ok:
            broken.append({**r, "reason": reason})

    # —— 判定 2：重复入库（同一文章多条）——
    groups = defaultdict(list)
    for r in results:
        k = norm_key(r["url"])
        if k:
            groups[k].append(r)
    dupes = [{"key": k, "items": v} for k, v in groups.items() if len(v) > 1]

    report = {
        "total": len(docs),
        "fetched": len(results),
        "retrieved": results,
        "errors": errors,
        "broken": broken,
        "duplicates": dupes,
    }
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n{'='*60}")
    print(f"取回 URL：{len(results)}/{len(docs)}（失败 {len(errors)}）")
    print(f"🚫 URL 不完整：{len(broken)} 篇")
    for b in broken[:20]:
        print(f"   · {b['reason']}")
        print(f"     {b['path']}{b['title'][:40]}")
        print(f"     {(b['url'] or '')[:110]}")
    if len(broken) > 20:
        print(f"   ... 另有 {len(broken)-20} 篇，见 {args.out}")
    print(f"♻️  重复入库：{len(dupes)} 组，多出 {sum(len(d['items'])-1 for d in dupes)} 篇")
    for d in dupes[:15]:
        print(f"   · [{d['items'][0]['path']}] {d['items'][0]['title'][:44]} × {len(d['items'])}")
    print(f"\n报告：{args.out}")
    return 1 if (broken or dupes) else 0


if __name__ == "__main__":
    sys.exit(main())
