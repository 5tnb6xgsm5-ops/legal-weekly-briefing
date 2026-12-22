# IMA 接入踩坑卡

> 从「配好 KB_ID」到「文章真正入库」之间最容易踩的坑，都在这。
> 本文只保留机理、判据与修复方法，不含任何个人知识库数据或运行记录；文中出现的 URL、标题、ID 均为合成示例。

## 接入链路总览

```
用户自建个人知识库(ima.qq.com)
    ↓
手动创建分类文件夹（14 个）
    ↓
获取 KB_ID + folder_id → 写入 ~/.config/legal-weekly/taxonomy.local.yaml（仓库版 taxonomy.yaml 恒为占位符）
    ↓
获取 API 凭证 → 写入 ~/.config/ima/{client_id,api_key}
    ↓
【选方式】scripts/import_ima.py(OpenAPI)
         或  WorkBuddy → ima-skills(import_urls)
         或  官方 OpenAPI（自备请求脚本）
    ↓
文章入库 ✅
```

## 13 个高频坑

| # | 症状 | 根因 | 解决 |
|---|------|------|------|
| 1 | `folder_id 非法 (222000)` | 文件夹**只能在网页端手动创建**，API 不能自动建 | 去 ima.qq.com 手动建文件夹 → 填 folder_id |
| 2 | Agent 说「只有只读工具」 | ima-mcp connector 暴露的是 search/get，不是 import_urls | 确保 ima-skills 已加载（对话中说「导入网页到知识库」验证），或用 CLI 直调 OpenAPI |
| 3 | `401 Unauthorized` | 凭证未配或格式错 | ima.qq.com → 设置 → API 密钥 → 生成 → 写入无空格无换行 |
| 4 | 导入后页面在根目录 | taxonomy 关键词没命中 → folder_id 为空 | 检查 taxonomy，补「债权人撤销权」「董监高」等冷门词 |
| 5 | 相同 URL 重复入库 | IMA `import_urls` **不自动去重** | 用 `imported_cache.jsonl` 记录已导入 URL |
| 6 | 一次传 >10 个 URL | IMA 限 10 个/次 | 分批；`import_ima.py` 自动处理 |
| 7 | 中文 URL 报 400 | URL 编码问题 | `urllib.parse.quote(url, safe=':/?&=#')` |
| 8 | 文档散落在知识库根目录 | 入库时 folder_id 为空，或历史文档早于 taxonomy 配置 | **用 `move_knowledge` 补移（异步生效，见下）**；根目录巡检见 `scripts/inspect_ima.py` |
| 9 | 全接口 `401 {"code":200002}` | API Key 过期（有效期约 1 个月） | 去 agent-interface **续期**（原凭证不变），见下 |
| 10 | 条目建了但正文抓不到，接口仍报成功 | URL 被**展示截断**（`sn` 不足 32 位）→ 微信返回「参数错误」；IMA 对坏链接静默成功 | 入库前跑 `scripts/url_guard.py`；`import_ima.py` 已内置拦截，见下 |
| 11 | 知识库里出现微博/政府网站等非公众号内容 | 三条通道绕过来源过滤（见下） | **`url_guard.py --source` 硬校验**（只放行公众号）；`import_ima.py` 已内置 |
| 12 | 脚本报「全部已入库，无需导入」但库里搜不到 | `imported_cache.jsonl` 被非导入动作（如 Phase 5 手工回填）写入 → 伪造"已入库"身份 → `filter_cached()` 静默跳过 | **回填只写队列不写 cache**；导入前回查 IMA 实存（`code=0`），见下 |
| 13 | **整期条目全被判「已在库」跳过，知识库实际没有入库** | `ima_importer.import_one()` 在**仅入队**时调用了 `save_cache(url)`，把「已入队待消费」误写成「已成功导入 IMA」→ 下一轮 `is_duplicate()` 全量误判重复 | **已修**：`save_cache` 只允许 `import_ima.py` 的 `record_imported()` 调用；见坑 13 展开 |

> ⚠️ 坑 12 与坑 13 是**同一语义错误的两条写入路径**：坑 12 是 Agent 手工回填写 cache，坑 13 是脚本自动入队写 cache。共同铁律——
> **`imported_cache.jsonl` 的唯一合法写入者是 `import_ima.py:record_imported()`，且必须在服务端确认导入成功后。**

### 坑 13 展开：仅入队即写 cache → 全期静默跳过

**症状**：某期候选跑完 pipeline，`imported=0`；队列里躺着**上一期的陈旧条目**。
更隐蔽的是——周报正常、门禁全绿、评分一切正常，**只有 IMA 那条线静默断了**。

**取证链**：
1. 队列与本期周报比对 → 全部是上期遗留
2. 实存核验（`search_knowledge`）→ 队列中多数**已在本期之前入库**（故不是"被漏导"，而是"陈货没清"）
3. 比对 `imported_cache.jsonl` 与实存 → cache 里记着「已入库」的一批本期 URL，`search_knowledge` 却查不到
4. 定位写入点：`scripts/ima_importer.py` 的 `import_one()` 在 `_enqueue()` 成功后紧接 `save_cache(url)`

**根因**：`save_cache` 的语义是「**已成功导入 IMA**」（`record_imported` 的凭据），
但 `import_one()` 只是「**已分类 + 已入队**」——两者之间还差一次真实的 API 调用。
写入后这些 URL 获得了"已入库"身份，`is_duplicate()` 在后续每一轮都会把它们判为重复、
静默跳过，直到 cache 被人工清理。**与坑 12 是同一根因的两个入口**。

**判据（每轮开工必查，一条命令）**：
```bash
cd ~/.workbuddy/skills/legal-weekly-briefing
python3 -c "
import sys; sys.path.insert(0,'scripts')
from ima_importer import article_key, load_cache_keys
ck=load_cache_keys()
import json
rows=[json.loads(l) for l in open('scripts/candidates_merged.jsonl') if l.strip()]
b=[r['title'] for r in rows if article_key(r['url']) in ck]
print('本期被 cache 拦截:',len(b),'条')
"
```
**拦截数 > 0 就要警觉**：先 `search_knowledge` 核验这些条目是否真在库里。
- 真在库 → 正常去重，放行
- 查不到 → **污染行**，按下面流程剔除

**修复流程**：
```bash
# 1. 备份（两处都要：scripts/ 下是脚本实际读的，顶层那份是历史遗留）
cp scripts/imported_cache.jsonl scripts/archive/imported_cache_$(date +%Y%m%d)_before_fix.jsonl.bak

# 2. 对被拦截条目逐条 search_knowledge 核验（成功字段是 code=0）
#    确认「库里搜不到」的才是污染行

# 3. 按归一化键剔除污染行（保留已核实存在的）
```

**根治**（已落代码）：`import_one()` 内删除 `save_cache(url)` 调用；
在 `save_cache` 函数上加语义警示 docstring。
抑制"pipeline 重跑生成重复 needs_llm"的正确手段是**回填后清空 `needs_llm_classify.jsonl`**，
与 cache 无关。

**附带发现**：pipeline 对同一份 `candidates_merged.jsonl` 重跑会**追加**队列而非覆盖，
导致队列出现成倍重复。收尾前必须按 `article_key` 去重队列。

### 坑 8 展开：移动已有文档到文件夹

**接口**：`openapi/wiki/v1/move_knowledge`（**未写进官方 api.md，但服务端真实存在**）

> 下面的命令行以 `ima_api.cjs` 为例——它是可选的第三方/自装 ima 命令行工具，**不在本仓库内**。没装也没关系：可用 `scripts/import_ima.py` 的封装，或用任意 HTTP 客户端按同样的 JSON 参数调官方 OpenAPI。

```bash
node ima_api.cjs "openapi/wiki/v1/move_knowledge" '{
  "src_knowledge_base_id": "<KB_ID>",
  "dst_knowledge_base_id": "<KB_ID>",
  "dst_folder_id": "folder_xxxx",
  "media_ids": ["wechatarticle_xxx", ...]
}'
```

**关键事实（踩坑记录）**：

1. **同库内换文件夹是支持的**——`src == dst` 传同一个 KB_ID 即可，`dst_folder_id` 指定目标文件夹。
2. 🔴 **响应是异步的，返回 `move_results:{}` 空 ≠ 失败**。
   调用后立即查询，文档往往仍在根目录，容易被误判为「假成功」；
   **过一段时间（十余分钟到半小时）再复查，文档才会出现在目标文件夹**。
   → **判据：调用后不要立刻验证，等十余分钟以上再查 `search_knowledge` 的 `parent_folder_id`。**
3. 参数名必须是 `media_ids`（复数数组）；`media_id` / `ids` / `knowledge_ids` 等会被静默忽略。
4. 必填字段只有 `src_knowledge_base_id` + `dst_knowledge_base_id`（缺失时 protobuf 报错暴露字段名）。
5. **`delete_knowledge` / `remove_knowledge` 等删除接口不存在**——「重导 + 删旧」路线走不通。
6. 客户端 UI 拖动也可行，但 IMA 窗口跨 Space 时会被自动化工具拒绝写操作；**优先用 API**。

**验证方法**（同样用 ima CLI 或 OpenAPI）：
```bash
node ima_api.cjs "openapi/wiki/v1/search_knowledge" '{"query":"文档标题","knowledge_base_id":"<KB_ID>"}'
# 看 parent_folder_id 是否等于目标 folder_id
```

**根目录巡检**：`python3 scripts/inspect_ima.py`（I1 断言）。I1 需要调用 IMA OpenAPI，仅在设了环境变量 `IMA_API_JS`（指向外部 `ima_api.cjs`）时执行，否则自动跳过（**跳过≠通过**）；没装该工具时可在 IMA 网页端核对根目录，日常入库与状态核查用 `scripts/import_ima.py`。

### 坑 9 展开：API Key 过期

**症状**：`~/.config/ima/client_id` + `api_key` 都在、格式正确（无空格无换行），但**所有接口**（含无需 KB 权限的 `check_skill_update`）统一返回：

```
HTTP 401
{"code":200002,"msg":"skill auth failed","data":{},"request_id":"..."}
```

**根因**：官方说明 **API Key 有效期约 1 个月**，到期需重新申请（不支持延长/一劳永逸）。典型表现：凭证文件曾经正常、某天起全接口统一 401，而本地文件内容看不出任何问题。

**判据（区分「格式错」坑 3 与「过期」坑 9）**：
- 坑 3（格式错）：文件内容可查出错字/空格/截断
- 坑 9（过期）：文件格式全对，且**连 `openapi/check_skill_update` 都 401**（该接口不需要 KB 权限，正常时必通）→ 凭证级失效
- 排除时间偏移干扰：对比本地时间与 `ima.qq.com` 的 HTTP `Date` 头（差几秒内即正常）

**修复（两步走）**：
1. **优先「续期」**：ima.qq.com/agent-interface → 登录 → 对已有 Key 执行**续期** → 原 Client ID 与 API Key **均不变**，本地凭证文件无需更新，接口立即恢复，队列里积压的条目随后可正常导入。最省事，首选。
2. **换 Key**（Key 丢失，或页面无续期入口时）：**先删除旧 Key 再获取**（Key 只展示一次）→ 写入 `~/.config/ima/api_key`（client_id 如一并变化需同步更新）。

**续跑（队列不丢）**：`run_pipeline.py` 的队列 `ima_import_queue.jsonl` 保留未截断；凭证修复后直接跑：

```bash
cd ~/.workbuddy/skills/legal-weekly-briefing && PYTHONPATH=scripts python3 scripts/import_ima.py
# 若系统 python 缺依赖（如 requests），改用装好依赖的虚拟环境解释器：python3 -m venv .venv && .venv/bin/pip install requests && .venv/bin/python scripts/import_ima.py
```

**预防**：建议每月到期前做一次**续期**（比换 Key 省事，原凭证不变）；`inspect_ima.py` 的 I1 巡检在未设 `IMA_API_JS`、未配本地 KB_ID 或凭证失效（API 返回非 0）时都会显示「跳过」——见到跳过要逐项核对原因（跳过≠通过）。

### 坑 10 展开：截断 URL 静默入库

**症状**：知识库里出现「标题正常、正文抓不到/空白」的条目；`import_urls` 与 `import_ima.py` 都报成功，**没有任何错误提示**。

**典型样本（合成示例，非真实文章）**：

```
https://mp.weixin.qq.com/s?__biz=MzA5EXAMPLEAw==&mid=2247500001&idx=1&sn=0123456789abcdef0
```

上面这条 `sn` 只有十几位；完整 `sn` 应为 **32 位十六进制**（例如 `0123456789abcdef0123456789abcdef` 这种长度）。拿一个 `sn` 不足 32 位的 URL 去调 `import_urls`，仍会返回 `{"code":0, "ret_code":0}` 并给出 `media_id` —— **服务端不报警**。

**证据链（把上面换成你自己的截断 URL 同样可复现）**：

| 序 | 测什么 | 结果 |
|----|--------|------|
| 1 | 直连该截断 URL | HTTP 200，正文为「**参数错误**」，响应头 `logicret: -2` |
| 2 | 直连完整 URL | 不再出现「参数错误」（转为「环境异常/去验证」，是 curl 无 cookie 的正常风控） |
| 3 | 扫本地全部数据文件（全部 `sn=` 值） | **全部 32 位十六进制，零异常** → 截断不来自周报流水线 |
| 4 | 长度对照 | 截断 URL 的字符数恰等于诊断输出的切片长度，与 agent trace 中 `print("  ", u[:N])` 的观察窗逐字符吻合 |
| 5 | 调 `import_urls` 传该截断 URL | 返回 `{"code":0, "ret_code":0}` 并给出 `media_id` —— **服务端不报警** |

**根因：AI 把截断显示输出抄回了入库参数**

这类事故往往不是"某处代码截断"，而是**同一轮任务内 AI 自产自销**：诊断脚本从队列读到的 URL 本是完整的，但打印时按固定字符数做了切片（如 `print("  ", u[:90])`）；AI 读了自己截断后的屏幕输出，把它当完整 URL 去构造 `import_urls` 参数——「看输出 → 抄参数」的连续动作，坏链接就此静默入库。

> **为什么本地文件扫不出问题**：诊断脚本是从队列读**完整** URL 再截断显示的；被抄回的是截断版，只存在于 trace 与 KB 中，从未落到任何本地文件——这就是为什么"扫本地全干净"却"库里有坏条目"。

**两个可操作的判定特征**：

1. **URL 侧**：`sn` 不足 32 位（截断常按整条 URL 的固定字符数切断，`sn` 只剩十几位）。
2. **条目侧**：坏条目的 **`title` 就是那串截断 URL**——IMA 抓取失败时不会用真实标题覆盖，标题停在 URL 上。故在 IMA 客户端里"标题是一串网址"的条目，基本可判定为坏条目。

**修复（四层）**：

1. **入库前校验**：`python3 scripts/url_guard.py <url>`（微信文章要求 `__biz/mid/idx/sn` 齐全且 `sn` 恰 32 位十六进制）。`import_ima.py` **已内置**——不合格条目阻断入库并打印完整 URL 与原因。
2. **逐条判定**：`import_ima.py` 的 `import_batches` 原先只看顶层 `code`、整批计成功，现改为读 `data.results[url].ret_code` 逐条判定。
3. **展示纪律（根因预防，最重要）**：**不要把 URL 截断后输出**（`u[:90]` / `url[:60]` 之类）——截断链接一旦被复制就会变成坏链接，且下游无法自证。若确实要缩写，须**显式标注"已截断"**并保留可复制的完整值（如另存文件、或打印完整 URL）。`render_html.py` 现统一展示**完整 URL**（卡片链接文字与 `href` 均为完整 URL，不再截断）。
4. **存量修复**：截断 `sn` 恰是完整 `sn` 的**严格前缀**，故可用本地归档补全——见下方「存量修复」。

**存量修复流程（`scripts/repair_kb_urls.py`）**：

```bash
# ① 扫全库，列出坏条目与重复（串行 + 0.5s 间隔，严防频控）
python3 scripts/scan_kb_tree.py kb_tree.json
python3 scripts/audit_kb_entries.py kb_tree.json --out kb_audit.json
# ② 看穿真实冗余：截断 URL 补全后再归一化分组
python3 scripts/analyze_duplicate_articles.py kb_audit.json <映射> --out dup_analysis.json
# ③ 生成待删清单（默认先跑 --dry-run）
python3 scripts/repair_kb_urls.py --audit kb_audit.json --map <映射> --dry-run
```

> 🔴 **铁律：修复截断条目前，必须先查这篇文章是否已在库。**
>
> 常见情形：一批坏条目对应的文章**早已有正常条目**（同一期周报正常入库过），坏条目只是冗余的一条。
> 此时「补全 URL 重新入库」是**错的**——它把「1 正常 + 1 坏」变成「1 正常 + 1 坏 + 1 新」，
> **反而成倍加剧重复**。
>
> 正确做法：**文章已在库 → 只删坏条目，不重新入库。** `repair_kb_urls.py` 已内置该判断
> （读 audit 的 `retrieved` 列表建键集合，命中则跳过入库并标注「无需重入」）。
>
> **推论**：判断"是否需要重新入库"的依据是**这篇文章在库里有没有可用副本**，而不是
> "这个 URL 是不是坏的"。坏 URL ≠ 内容丢失。

**重复入库的检测盲区**：坏条目的 URL 是截断的，直接按 URL 分组会把它与同篇文章的正常条目
**分到不同组**，导致重复漏报。必须先用完整 URL 映射补全截断 sn 再归一化——
这就是 `analyze_duplicate_articles.py` 的用途。全库直接分组与补全后归一化分组的结果常常差出一批重复组。

**⚠️ 限流红线**：`get_media_info` 并发过高会触发 `code=200001 请求频率超限`，此后**全量被拒**（含正常的 `check_skill_update`）。必须**串行 + ≥0.5s 间隔**（留点余量更稳）。全库体检视库容而定，通常需数十分钟，请放在后台或分批跑。

**🔴 空壳条目 API 删不掉**：`delete_knowledge` / `del_knowledge` / `remove_knowledge` / `knowledge_delete` / `delete_media` / `delete_doc` / `batch_delete_knowledge` 实测**全部 404**（`move_knowledge` 有效，可作隔离用）。只能到 IMA 网页端手动删除。**建议先用 `move_knowledge` 把坏条目集中到一个「待删除」文件夹，再一次性手删**——避免它们散落在正常分类里污染检索。

### 坑 11 展开：非公众号内容混进知识库

**症状**：知识库「法院公众号/XX」分类下出现**微博链接**、**地方政府网站**等非公众号内容，需手动逐个删除。

**典型样本（合成示例，非真实条目）**：

| 条目（IMA 显示的标题） | URL 形态 | 落在哪 |
|---|---|---|
| `微博正文 - 微博` | `https://example.org/weibo/0000000000`（站外社交平台链接） | 法院公众号/侵权 |
| `某区信息公开大厅` | `https://example.org/gov/notice-0000.html`（地方政府网站） | 法院公众号/合同借贷 |

> 注：站外链接**入库时标题往往还是正常的文章标题**，
> 但 IMA 抓不到其正文（需登录 / JS 渲染），条目名于是回退成网页 title「微博正文 - 微博」。
> **推论**：客户端里「标题像网页 title」的条目，往往就是抓取失败的站外链接。

**根因：三条通道都能让非公众号内容进入 IMA 队列**

| # | 通道 | 机制 |
|---|------|------|
| ① | **`gov.cn` 误判** | `run_pipeline.classify_source` 原写法 `'gov.cn' in url` 把**任意**政府网站判为「国务院/部委」，而该类目在 `court_sources` 导入白名单内 → 通过过滤（某地方司法局站点就会因此被判为「国务院/部委」） |
| ② | **Agent 手工写队列** | Phase 5/6 由 Agent 手工回填 `ima_import_queue.jsonl`，**不经过** `run_pipeline` 的 `court_sources` 过滤。排查线索：手工写入的条目字段名可能沿用旧写法（如 `category_name`），而 `import_one._enqueue` 写的是 `category` |
| ③ | **缺来源硬校验** | 全链路只校验「URL 是否完整」，**从不校验「来源是否该入库」**。站外链接的 `classify_source` 结果（如 `weibo.com`）根本不在白名单却照样入库 |

**为什么 AI+法律板块是高风险源**：`SKILL.md` Phase 2.5 要求 WebSearch 补充「AI+法律」动态（国外 3 + 国内 2），
这些来源**天然是非微信网页**（Reuters / Legal Futures / 政府网站 / 微博 / 澎湃 / 头条）。
`classify_source` 有一处防护（`is_ai_legal` 时 `title` 不参与权属判定），
但它**只挡住 title 误判**，挡不住上述三条通道。

**修复（三层，硬门禁优先）**

1. **入库前来源硬校验**（核心，覆盖全部写入路径）：
   ```bash
   python3 scripts/url_guard.py --source <url>                    # 单条
   ```
   批量条目请用字段级自检（`url_guard.check_entry(url, enforce_source=True)` 逐行读取队列，见 SKILL.md Phase 6 示例）——**不要**用 `--source --stdin < queue.jsonl` 喂 JSONL 队列：该模式按「每行一个裸 URL」解析，会把整行 JSON 当 URL，全量误报 `URL 无域名`。
   白名单常量 `ALLOWED_SOURCE_HOSTS = ('mp.weixin.qq.com',)`。
   `import_ima.py` 的 `apply_url_guard()` **已内置**。这是唯一能同时堵住
   「脚本 / 手工 / MCP」三条路径的防线——**因为入库动作之前，所有路径都要过这一关**。
2. **收紧 `classify_source` 的 gov.cn 判定**：只认中央级域名（`gov.cn` / `www.gov.cn`），
   地方站点按域名回落到真实来源，不再误判为「国务院/部委」。
3. **域名伪装防护**：白名单匹配用 `host == 白名单` 或 `host.endswith('.' + 白名单)`——
   `mp.weixin.qq.com.evil.com` 与 `notmp.weixin.qq.com` 均被正确拒绝（已进自检用例）。

**验证**（自检用例覆盖完整/截断/伪装域名等合成样本）：
```bash
python3 scripts/url_guard.py --self-test
# 期望：完整性自检 + 来源白名单自检全部通过
```

**存量清理**：API 无删除能力（见坑 10 / 坑 5），需 IMA 网页端手删。
定位技巧——**坏条目的分类往往不对**（例如站外社交链接落在「侵权」、政府网站落在「合同借贷」），
可先按分类抽查。

**AI+法律板块的正确处理**：该板块内容**只进周报阅读区，不入 IMA**。
知识库只收「法院公众号」分类下的公众号文章。

### 坑 12 展开：去重缓存被污染 → 真实条目被「静默跳过」

**症状**：`import_ima.py` 打印「✅ 全部条目均已入库，无需导入」并 `exit 0`，
报告中 `ok: 0 / fail: 0 / skipped_duplicate: N`。**表面全绿，实际一条都没进库。**

**根因**：`imported_cache.jsonl` 的语义是「**已成功导入 IMA 知识库**」，
而不是「已分类 / 已入队」。任何**不是由导入成功**触发而写进去的条目，都是在伪造"已入库"身份。

具体到本项目，污染来源是 **Phase 5 手工回填 needs_llm 分类结果**：
早期规范（见版本历史 v3.5.2）曾要求回填时「并同步将 URL 写入 `imported_cache.jsonl`」——这正是污染源；
该要求本身有误，已在后续版本撤回。

**放大因素**：`load_cache()` 为兼容历史格式把**纯 URL 行**与 **JSON 行**一视同仁读作键。
这个兼容是必要的，但若同时允许**制造** JSON 行，就等于给了污染行合法身份。
（纯 URL 行 = `save_cache` / `record_imported` 所写，代表真已入库；
JSON 行 = 手工回填所写，**不代表已入库**。）

**判据与修复流程**：

```bash
# 1. 不要盲信「无需导入」——回查 IMA 实存（成功字段是 code=0，不是 ret_code）
# 2. 若实存数 < 队列数，看缓存尾部行格式：JSON 行 = 污染嫌疑
grep -c '^{' scripts/imported_cache.jsonl

# 3. 备份
cp scripts/imported_cache.jsonl scripts/archive/imported_cache_<date>_before_fix.jsonl.bak

# 4. 按归一化键剔除污染行
python3 -c "
import sys, json; sys.path.insert(0,'scripts')
from ima_importer import article_key
false_keys = {article_key(json.loads(l)['url']) for l in open('scripts/ima_import_queue.jsonl') if l.strip()}
kept = [s for s in (x.rstrip('\n') for x in open('scripts/imported_cache.jsonl')) if s.strip() and article_key(json.loads(s).get('url','') if s.startswith('{') else s) not in false_keys]
open('scripts/imported_cache.jsonl','w').write('\n'.join(kept)+'\n')
"

# 5. 重跑导入——成功后 record_imported 会补写纯 URL 行，格式自愈
python3 scripts/import_ima.py
```

**根治**（已落代码与 SKILL.md）：Phase 5 回填**只写 `ima_import_queue.jsonl`**。
抑制 pipeline 重跑重复生成 needs_llm 的正确手段是回填后**清空 `needs_llm_classify.jsonl`**，
而不是写 cache。

## 凭证获取路径

```
ima.qq.com/agent-interface → 登录（跳转 ima 客户端）→ 获取 API Key
→ 复制 Client ID → echo "xxx" > ~/.config/ima/client_id
→ 复制 API Key  → echo "xxx" > ~/.config/ima/api_key
```

> ⚠️ **API Key 有效期约 1 个月**，到期前建议续期（原凭证不变）；如 Key 丢失需换新，先删除旧 Key 再获取（Key 只展示一次）——见坑 9。

## 检测是否就绪

在 WorkBuddy 对话中执行：
```
Agent，帮我把 https://example.com 导入我的 IMA 知识库
```
→ 成功说明链路通。失败则看对应症状查上表。
