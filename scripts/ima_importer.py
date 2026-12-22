#!/usr/bin/env python3
"""IMA 知识库导入模块（开源化：幂等 + 失败队列 + 配置驱动 + 队列解耦）

职责：
- 从 config/taxonomy.yaml 解析领域 → folder_id
- 导入前查重（imported_cache.jsonl，url 为键）
- 分类决策后写入 ima_import_queue.jsonl（待导入队列）
- 失败写入 failed_import.jsonl + 指数退避重试
- 多领域命中 → 主领域优先，副类记录

设计：本模块不直接调用 IMA API。它产出"待导入队列"，由外层客户端消费：
- WorkBuddy 环境：自动化运行时读取队列 → 调用 ima-skill 的 import_urls MCP 工具
- 开源用户：可用 IMA OpenAPI / 客户端手动导入队列中的 url+folder_id
这样 Python 模块保持可测试、不耦合 MCP 运行时，且不硬编码凭证。
"""
import json, time, sys, os, re
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None

BASE = Path(__file__).resolve().parent
from config_loader import find_config, load_config

# taxonomy 读取优先级：
#   0. LEGAL_WEEKLY_CONFIG_DIR（若设）——运行时注入的配置目录，最高优先
#   1. 本地真实配置（~/.config/legal-weekly/taxonomy.local.yaml，含用户自建 KB_ID/folder_id）
#   2. 仓库配置（assets/config/taxonomy.yaml|json，仓库版恒为占位符——真实值不入 git）
# 注意：必须每次调用重新解析——模块级冻结会让 LEGAL_WEEKLY_CONFIG_DIR 注入失效。
_LOCAL_TAXONOMY = Path.home() / ".config" / "legal-weekly" / "taxonomy.local.yaml"
_TAXONOMY_DIRS = [BASE.parent / "assets" / "config", BASE / "config"]
CACHE = BASE / "imported_cache.jsonl"
FAILED = BASE / "failed_import.jsonl"
NEEDS_LLM = BASE / "needs_llm_classify.jsonl"


def taxonomy_path():
    """解析 taxonomy 路径（每次调用重新解析）。"""
    if not os.environ.get('LEGAL_WEEKLY_CONFIG_DIR') and _LOCAL_TAXONOMY.exists():
        return _LOCAL_TAXONOMY
    return find_config(_TAXONOMY_DIRS, "taxonomy")


def load_taxonomy():
    return load_config(taxonomy_path())


def classify(title, tags=None):
    """返回 (primary_category, folder_id, secondary_categories)。无命中返回 (None, uncategorized_folder_id, [])。"""
    tax = load_taxonomy()
    if not tax:
        return None, "", []
    cats = tax.get('categories', [])
    text = (title or '') + ' ' + ' '.join(tags or [])
    matched = []
    for c in cats:
        kw = c.get('keywords', [])
        if any(k in text for k in kw):
            matched.append(c)
    if not matched:
        return None, tax.get('uncategorized_folder_id', ''), []
    # 主领域：priority 最高；并列取首个
    matched.sort(key=lambda c: c.get('priority', 0), reverse=True)
    primary = matched[0]
    secondary = [c['name'] for c in matched[1:]]
    return primary['name'], primary.get('folder_id', ''), secondary


def load_cache():
    """读取已入库 URL 集合。

    ⚠️ 必须兼容两种历史格式：
      - 纯 URL 行：`http://mp.weixin.qq.com/s?...`（本模块 save_cache 所写）
      - JSON 行：`{"url": "...", "title": "...", "ts": ...}`（早期手工回填所写）
    若直接 `set(line.strip() for line in f)`，会把 JSON 行**整串**当 URL 存进集合，
    导致这些条目在 `url in cache` 判断时**永远返回 False**——查重对它们彻底失效，
    是"同文重复入库"的直接成因之一。
    """
    if not CACHE.exists():
        return set()
    urls = set()
    with open(CACHE, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            if line.startswith('{'):
                try:
                    u = json.loads(line).get('url', '')
                    if u:
                        urls.add(u)
                    continue
                except json.JSONDecodeError:
                    pass          # 损坏的 JSON 行，按纯 URL 兜底处理
            urls.add(line)
    return urls


def article_key(url):
    """提取文章身份键，用于跨期去重。

    为什么不用完整 URL 字符串：同一篇文章的链接存在多种变体——http/https、
    带不带 chksm、带不带 #rd 锚点。完整字符串匹配会把同一篇判成两篇。
    微信文章用 (__biz, mid, idx) 三元组（文章的真实身份，与 sn 冗余但更稳定）；
    非微信 URL 退化为去锚点、去 query 的原值。
    """
    if not url:
        return ''
    m = re.match(r'.*mp\.weixin\.qq\.com.*[?&]__biz=([^&#]+).*[?&]mid=([^&#]+).*[?&]idx=([^&#]+)',
                 url)
    if m:
        return 'wx|%s|%s|%s' % (m.group(1), m.group(2), m.group(3))
    return 'raw|' + url.split('#')[0].rstrip('/')


def load_cache_keys():
    """返回已入库文章的**归一化键**集合（见 article_key）。

    比 load_cache() 的原始 URL 集合更鲁棒：能识别 http/https、chksm、#rd 等变体。
    """
    return {article_key(u) for u in load_cache() if u}


def is_duplicate(url, cache_keys=None):
    """判断 URL 是否已入库。cache_keys 为 None 时实时读盘。"""
    if cache_keys is None:
        cache_keys = load_cache_keys()
    return article_key(url) in cache_keys


def save_cache(url):
    """标记「该 URL 已成功导入 IMA 知识库」。

    ⛔ 语义铁律：本函数**只允许**由 import_ima.py 的
    record_imported() 在服务端确认导入成功后调用。绝不可在「仅入队」环节调用——
    否则条目会被打上「已入库」身份，下一轮 is_duplicate() 判为重复、静默跳过，
    造成「队列看着有货、知识库实则没进」的假成功。
    """
    with open(CACHE, 'a') as f:
        f.write(url + '\n')


def load_failed():
    if not FAILED.exists():
        return []
    with open(FAILED) as f:
        return [json.loads(line) for line in f if line.strip()]


def save_failed(entry):
    with open(FAILED, 'a') as f:
        f.write(json.dumps(entry, ensure_ascii=False) + '\n')


def save_needs_llm(entry):
    """无法分类的条目写入 needs_llm_classify.jsonl，由 Agent 按 SKILL.md Step 5 做 LLM 批量兜底分类。"""
    with open(NEEDS_LLM, 'a') as f:
        f.write(json.dumps(entry, ensure_ascii=False) + '\n')


def import_one(url, title, max_retries=3, backoff=2, digest=''):
    """决定单条是否导入 IMA，并写入待导入队列。

    返回 dict: {url, status, folder_id, category, error}
    status: 'queued'（已写入待导入队列）| 'skipped_duplicate' | 'failed' | 'needs_llm'（分类未命中，待 LLM 兜底）

    digest: 文章摘要（可选）。**不参与 classify()**——分类引擎
      行为保持不变（仍只用标题，避免改变既有归类结果）。它的唯一用途是随
      needs_llm 条目一起落盘，让 Phase 5 的 LLM 兜底能拿到「标题 + 摘要」判断。
      背景：法院公众号主流为**叙事型标题**（如「家中下水道返污水 损失该由谁来赔？」），
      仅靠标题做子串匹配时分类命中率低；而 LLM 拿到摘要后语义判断更准。
      放在参数末位是为保持向后兼容（原有位置参数调用不受影响）。

    设计：本模块不直接调用 IMA API。它负责"分类决策 + 幂等查重 + 队列写出"，
    真正的 import_urls 调用由外层（WorkBuddy MCP / 用户客户端）读取队列后执行。
    这样 Python 模块保持可测试、不耦合 MCP 运行时，开源用户可用任意 IMA 客户端消费队列。
    """
    cache = load_cache()
    if url in cache:
        return {"url": url, "status": "skipped_duplicate", "folder_id": "", "category": "", "error": ""}

    category, folder_id, secondary = classify(title)
    # 占位符检测：taxonomy.yaml 未配置（仓库默认版）时 folder_id 是占位符，
    # 视为未分类 → needs_llm，避免把条目 queued 到无效 folder
    if folder_id and "YOUR_" in folder_id:
        folder_id = ""
    if not folder_id:
        # 无 folder_id（分类未命中且未配置兜底）-> 写入 needs_llm_classify.jsonl，由 Agent LLM 兜底分类（SKILL.md Step 5）
        # 带 digest：仅标题对叙事型标题无从判断，LLM 需要摘要才能准确归类
        entry = {"url": url, "title": title, "ts": time.time()}
        if digest:
            entry["digest"] = digest
        save_needs_llm(entry)
        return {"url": url, "status": "needs_llm", "folder_id": "", "category": category or "", "error": "unclassified"}

    # 重试：队列写出可能因 IO 失败，退避重试
    # ⛔ 此处**不写** imported_cache.jsonl：那一步的语义是「已成功导入 IMA」，
    #    而这里只是「已入队待消费」，两者相差一次真实的 API 调用。
    #    写错会让本期条目在下一轮被 is_duplicate() 静默跳过。
    #    真正的 cache 写入由 import_ima.py 的 record_imported() 在导入成功后完成。
    last_err = ""
    for attempt in range(max_retries):
        try:
            _enqueue(url, title, folder_id, category, secondary)
            return {"url": url, "status": "queued", "folder_id": folder_id, "category": category or "", "error": ""}
        except Exception as e:
            last_err = str(e)
            time.sleep(backoff ** attempt)

    entry = {"url": url, "title": title, "folder_id": folder_id, "error": last_err, "ts": time.time()}
    save_failed(entry)
    return {"url": url, "status": "failed", "folder_id": folder_id, "category": category or "", "error": last_err}


def _enqueue(url, title, folder_id, category, secondary):
    """将待导入条目追加到队列文件，供外层 IMA 客户端消费。

    队列格式（JSONL）：{url, title, folder_id, category, secondary, ts}
    外层消费后调用 import_urls(knowledge_base_id, folder_id, [url])。
    """
    queue = BASE / "ima_import_queue.jsonl"
    record = {
        "url": url,
        "title": title,
        "folder_id": folder_id,
        "category": category,
        "secondary": secondary,
        "ts": time.time(),
    }
    with open(queue, 'a') as f:
        f.write(json.dumps(record, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    # CLI: python3 ima_importer.py < url_list.jsonl
    # 每行: {"url":..., "title":...}
    results = []
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        r = import_one(obj['url'], obj.get('title', ''))
        results.append(r)
        print(json.dumps(r, ensure_ascii=False))
    queued = sum(1 for r in results if r['status'] == 'queued')
    failed = sum(1 for r in results if r['status'] == 'failed')
    print(f"# summary: queued={queued} failed={failed} total={len(results)}", file=sys.stderr)
    print("# 待导入队列已写入 ima_import_queue.jsonl，由外层 IMA 客户端（MCP/API/手动）消费", file=sys.stderr)
