#!/usr/bin/env python3
"""读取 run_pipeline.py 产出的 ima_import_queue.jsonl 并直调 IMA OpenAPI 全量导入。

与 run_pipeline.py 的分工：
- run_pipeline.py Stage 5: 评分 → 分类 → 写入 ima_import_queue.jsonl（数据准备层）
- import_ima.py: 读取队列 → 调 IMA OpenAPI 导入 → 状态核查（执行层）

不再独立重建队列或重新评分——单一入口避免双轨不一致。
"""
import json, time, os, sys
from pathlib import Path
from datetime import date
from collections import defaultdict

BASE = Path(__file__).resolve().parent
IMA_CFG = Path.home() / ".config/ima"
QUEUE_FILE = BASE / "ima_import_queue.jsonl"


def load_queue():
    """从 ima_import_queue.jsonl 读取待导入条目。"""
    if not QUEUE_FILE.exists():
        print("⚠️  ima_import_queue.jsonl 不存在，请先运行 run_pipeline.py")
        sys.exit(1)
    items = []
    for line in open(QUEUE_FILE):
        line = line.strip()
        if line:
            items.append(json.loads(line))
    if not items:
        print("⚠️  ima_import_queue.jsonl 为空，无待导入条目")
        sys.exit(0)
    return items


def load_kb_id():
    """加载 KB_ID 并做安全门禁（占位符阻断）。

    走 ima_importer.taxonomy_path() 的解析优先级（本地真实配置
    ~/.config/legal-weekly/taxonomy.local.yaml 优先，仓库版为占位符），
    与分类器保持一致——否则本地已配置时仍会被仓库占位符误阻断。
    """
    from ima_importer import taxonomy_path
    from config_loader import load_config
    taxonomy = taxonomy_path()
    kb_id = (load_config(taxonomy) or {}).get('knowledge_base_id', '')
    # YAML 未加引号的纯数字会被解析成 int；先统一转为字符串再做占位符检查与请求拼接
    kb_id = str(kb_id if kb_id is not None else '').strip()

    _FORBIDDEN = {"YOUR_KNOWLEDGE_BASE_ID", "YOUR_KB_ID", "your_knowledge_base_id", ""}
    if kb_id in _FORBIDDEN or kb_id.startswith("YOUR_") or kb_id.startswith("REPLACE"):
        print("\n⚠️  ================================================================")
        print("⚠️  阻断: taxonomy 配置中 knowledge_base_id 仍为占位符")
        print(f"⚠️  解析到的配置: {taxonomy}")
        print("⚠️  请先配置你的 IMA 知识库 ID（~/.config/legal-weekly/taxonomy.local.yaml）")
        print("⚠️  ================================================================\n")
        sys.exit(1)
    return kb_id


def apply_url_guard(qitems):
    """入库前校验——来源白名单 + URL 完整性。两类事故的唯一防线。

    为什么必须在这里拦：

    ① **URL 完整性**：IMA `import_urls` 对一条「参数错误」的微信链接仍返回
       `ret_code=0` 并照常建条目，正文却抓不到——服务端不提供任何失败信号。
    ② **来源污染**：知识库可能混入微博链接与地方政府网站。三条绕过通道：
       run_pipeline 把任意 `.gov.cn` 误判为「国务院/部委」（在 IMA 白名单内）、
       手工写队列时不经过 court_sources 过滤、全链路无来源硬校验。
       原则：**只让高质量的公众号内容入库**。

    本函数是覆盖全部写入路径（脚本 / 手工 / MCP）的统一闸门。

    返回 (合格条目, 不合格列表)，不合格元素为 (item, reason, hint)。
    """
    from url_guard import check_entry
    ok_items, bad = [], []
    for q in qitems:
        passed, reason, hint = check_entry(q.get("url", ""), enforce_source=True)
        if passed:
            ok_items.append(q)
        else:
            bad.append((q, reason, hint))

    if bad:
        print(f"\n🚫 入库前校验：{len(bad)} 条不合格，已阻断")
        for q, reason, hint in bad:
            print(f"  · {reason}")
            print(f"    标题: {q.get('title', '')[:40]}")
            print(f"    URL : {q.get('url', '')}")
            if hint:
                print(f"    → {hint}")
        print("  💡 来源类：本项目只入库微信公众号内容（AI+法律板块的国外/国内科技媒体")
        print("     与博文属周报阅读素材，不入知识库）。见 references/ima-pitfalls.md 坑 11。")
        print("  💡 完整性类：IMA 对坏链接仍返回 ret_code=0 并生成空壳文档，服务端无失败信号。")
    return ok_items, bad


def import_batches(qitems, kb_id):
    """按 folder_id 分组，每批 ≤10 条，调 IMA OpenAPI。

    返回 (ok, fail, failed)；failed 元素为 (url, title, ret_code)。

    判定必须看 data.results 里**每条 URL 的 ret_code**：顶层 code=0 只表示请求被受理，
    不代表链接可用（见 apply_url_guard 说明）。原先只看顶层 code 且整批计成功，
    会把一条坏链接所在整批判为「成功」。
    """
    import requests
    API = "https://ima.qq.com/openapi/wiki/v1/import_urls"
    client_id = (IMA_CFG / "client_id").read_text().strip()
    api_key = (IMA_CFG / "api_key").read_text().strip()
    headers = {
        "ima-openapi-clientid": client_id,
        "ima-openapi-apikey": api_key,
        "Content-Type": "application/json",
    }

    groups = defaultdict(list)
    for q in qitems:
        groups[q.get("folder_id", "")].append(q)

    ok_total = 0
    fail_total = 0
    failed = []
    for folder_id, items in groups.items():
        fid_short = folder_id[:20] if folder_id else "(根目录)"
        for i in range(0, len(items), 10):
            batch = items[i:i+10]
            urls = [b["url"] for b in batch]
            payload = {"knowledge_base_id": kb_id, "folder_id": folder_id, "urls": urls}
            try:
                r = requests.post(API, headers=headers, json=payload, timeout=30)
                j = r.json()
            except Exception as e:
                fail_total += len(batch)
                failed += [(b["url"], b.get("title", ""), f"exception:{e}") for b in batch]
                print(f"  ❌ 异常 folder={fid_short}: {e}")
                continue

            if j.get("code") != 0:
                fail_total += len(batch)
                failed += [(b["url"], b.get("title", ""), j.get("code")) for b in batch]
                print(f"  ❌ 请求失败 folder={fid_short} {len(batch)} 条: "
                      f"code={j.get('code')} {j.get('msg')}")
                continue

            results = (j.get("data") or {}).get("results") or {}
            batch_ok, batch_failed = 0, []
            for b in batch:
                rc = (results.get(b["url"]) or {}).get("ret_code", -1)
                if rc == 0:
                    batch_ok += 1
                else:
                    batch_failed.append((b["url"], b.get("title", ""), rc))
            ok_total += batch_ok
            fail_total += len(batch_failed)
            failed += batch_failed

            if not batch_failed:
                print(f"  ✅ 导入成功 folder={fid_short} {batch_ok} 条")
            else:
                print(f"  ⚠️  部分失败 folder={fid_short} 成功 {batch_ok}/{len(batch)} 条")
                for u, t, rc in batch_failed:
                    print(f"      ret_code={rc} | {t[:30]} | {u}")

    return ok_total, fail_total, failed


def check_imports(qitems, kb_id):
    """导入后状态核查：检查各条目是否已在 KB 中可检索。

    由于 IMA 解析 MP 文章需要较长时间（数小时），30 秒后立即检查通常全量报"未找到"。
    这是正常的延迟现象，非导入失败。本检查提供参考信息，不影响导入成功判定。
    """
    import requests
    client_id = (IMA_CFG / "client_id").read_text().strip()
    api_key = (IMA_CFG / "api_key").read_text().strip()
    headers = {
        "ima-openapi-clientid": client_id,
        "ima-openapi-apikey": api_key,
        "Content-Type": "application/json",
    }
    SEARCH_API = "https://ima.qq.com/openapi/wiki/v1/search_knowledge"

    print("\n⏳ 等待 IMA 解析（30秒）...")
    time.sleep(30)

    found = 0
    not_found = 0
    for q in qitems:
        url = q["url"]
        try:
            resp = requests.post(SEARCH_API,
                json={"query": url.split("/")[-1][:20], "knowledge_base_id": kb_id, "cursor": ""},
                headers=headers, timeout=10)
            items = resp.json().get("data", {}).get("info_list", [])
            if items and any(item.get("media_id") for item in items):
                found += 1
            else:
                not_found += 1
        except Exception:
            not_found += 1

    print(f"\n📊 导入后状态: 可检索 {found}/{len(qitems)}，解析中 {not_found}/{len(qitems)}")
    if not_found > 0:
        print(f"   💡 IMA 解析 MP 文章通常需数小时，30 秒后暂不可检索为正常现象。")
        print(f"      建议 2-4 小时后在 IMA 网页端确认。")
    else:
        print("   ✅ 全部可检索")
    return found, not_found


def filter_cached(qitems):
    """跨期去重：跳过已入库文章。返回 (待导入, 已跳过)；跳过元素为 (item, key)。

    ⚠️ 为什么必须在**这里**做：
        查重逻辑若只存在于 `ima_importer.import_one()`（写队列环节），而实际入库
        由本脚本直调 API——这条路径既不读也不写 cache，`imported_cache.jsonl` 会
        形同虚设：`import_one` 写进去的 URL 从未被消费。相邻两期抓取窗口重叠时，
        同一篇文章会被重复导入。因此入库前必须在这里按 cache 再查一次重。

    用归一化键判重（`ima_importer.article_key`），可识别 http/https、chksm、#rd 变体。
    """
    from ima_importer import load_cache_keys, article_key
    cache_keys = load_cache_keys()
    todo, skipped = [], []
    for q in qitems:
        key = article_key(q.get("url", ""))
        if key in cache_keys:
            skipped.append((q, key))
        else:
            todo.append(q)

    if skipped:
        print(f"\n♻️  跨期去重：{len(skipped)} 条已入库，跳过")
        for q, k in skipped[:10]:
            print(f"  · {q.get('title', '')[:44]}")
        if len(skipped) > 10:
            print(f"  ... 另 {len(skipped) - 10} 条")
        print(f"  💡 判重依据 imported_cache.jsonl 的归一化键（{len(cache_keys)} 个）")
    return todo, skipped


def record_imported(qitems):
    """导入成功后写入 imported_cache.jsonl，供下期去重。

    写纯 URL 行（与 ima_importer.save_cache 格式一致）。load_cache() 已兼容
    纯 URL 行与 JSON 行两种历史格式。
    """
    from ima_importer import save_cache
    n = 0
    for q in qitems:
        u = q.get("url", "")
        if u:
            save_cache(u)
            n += 1
    if n:
        print(f"  📝 已记入去重缓存：{n} 条")
    return n


def main():
    qitems = load_queue()
    kb_id = load_kb_id()

    print(f"📋 加载队列：{len(qitems)} 条（来源: {QUEUE_FILE.name}，由 run_pipeline.py 产出）")
    missing_score = 0
    for q in qitems:
        fid = q.get("folder_id", "")[:20] or "(根目录)"
        cat = q.get("category") or "-"
        score = q.get('score', '?')
        source = q.get('source', '?')
        if score == '?' or score is None:
            missing_score += 1
        print(f"  【{score}】{source} | {cat} | {fid} | {q['title'][:40]}")
    if missing_score:
        print(f"  ⚠️ {missing_score} 条缺少 score 字段（不影响 IMA 导入）")

    # 入库前 URL 完整性校验（IMA 对坏链接静默成功，必须本地拦截）
    qitems, blocked = apply_url_guard(qitems)
    if not qitems:
        print("\n⚠️  校验后无合格条目，终止导入。修好 URL 后重跑本脚本即可续跑。")
        sys.exit(1)

    # 跨期去重（cache 命中即跳过，防窗口重叠导致的重复入库）
    qitems, skipped = filter_cached(qitems)
    if not qitems:
        print("\n✅ 全部条目均已入库，无需导入。")
        report = {
            "date": date.today().isoformat(),
            "ok": 0, "fail": 0,
            "blocked": [{"title": q.get("title", ""), "url": q.get("url", ""), "reason": r}
                        for q, r, _ in blocked],
            "skipped_duplicate": [{"title": q.get("title", ""), "url": q.get("url", "")}
                                  for q, _ in skipped],
            "failed": [], "queue": [], "source": str(QUEUE_FILE.name),
        }
        with open(BASE / "ima_import_report.json", "w") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        if blocked:
            print(f"❌ 有 {len(blocked)} 条被 URL 门禁阻断（见 ima_import_report.json 的 blocked）→ 退出码 1")
            return 1
        return 0

    print(f"\n🚀 开始导入 IMA 知识库...")
    ok, fail, failed = import_batches(qitems, kb_id)
    print(f"\n📊 IMA 导入统计：成功 {ok} 条，失败 {fail} 条")
    if blocked:
        print(f"   🚫 另有 {len(blocked)} 条 URL 不合格，已在入库前阻断")
    if skipped:
        print(f"   ♻️  另有 {len(skipped)} 条已入库，已跳过")

    # 写导出去重缓存（仅成功的条目——失败的留待下期重试）
    succeeded_urls = {q.get("url") for q in qitems} - {u for u, _, _ in failed}
    record_imported([q for q in qitems if q.get("url") in succeeded_urls])

    # 写导入报告
    report = {
        "date": date.today().isoformat(),
        "ok": ok, "fail": fail,
        "skipped_duplicate": [{"title": q.get("title", ""), "url": q.get("url", "")}
                              for q, _ in skipped],
        "blocked": [{"title": q.get("title", ""), "url": q.get("url", ""), "reason": r}
                    for q, r, _ in blocked],
        "failed": [{"url": u, "title": t, "ret_code": rc} for u, t, rc in failed],
        "queue": qitems,
        "source": str(QUEUE_FILE.name),
    }
    with open(BASE / "ima_import_report.json", "w") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    # 状态核查
    check_imports(qitems, kb_id)
    if fail > 0:
        print(f"❌ IMA 导入未全部成功：成功 {ok} 条 / 失败 {fail} 条 → 退出码 1")
        return 1
    if blocked:
        print(f"❌ 部分条目被 URL 门禁阻断未导入：阻断 {len(blocked)} 条 / 成功 {ok} 条 → 退出码 1")
        return 1
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print("用法: python3 scripts/import_ima.py   （无命令行参数；直接执行队列导入。传入任何参数都会拒绝执行，避免 --help 误触发真实导入）")
        sys.exit(2)
    sys.exit(main())
