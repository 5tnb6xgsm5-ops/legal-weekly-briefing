---
name: 法律周报
description: "用户说「生成法律周报」「帮我筛法院公众号文章」「法律简报」「案例入库」时触发。从五个法院公众号（上海一中院/二中院/山东高法/中国应用法学/人民司法杂志社）文章中用可解释的 k-NN 评分引擎（八判据驱动）筛出 12 条精品（AI+法律 5 + 纯法律 7，AI 部分国外优先），其余达到阈值（默认 7.0）的法院白名单源文章入库 IMA 知识库做 RAG。"
author: "吴律（AI严肃使用中）"
agent_created: true
version: 3.5.32
load: on_demand
---

# 法律周报自动化 · Legal Weekly Briefing

## 全局禁令（Agent 铁律）

> 以下规则在整个 skill 执行期间**必须遵守**。违反任一条 = 交付阻断。

| 场景 | 必须遵守 | 不应发生 |
|------|---------|---------|
| IMA 知识库 | 仅限用户自建个人 KB，使用前确认归属 | 不应指引订阅/加入/接受邀请非自建 KB |
| KB_ID | 用 `YOUR_KNOWLEDGE_BASE_ID` 占位符；用户提供后先确认「是自建的吗？」再写入 | 不应提供或暗示任何具体 KB_ID（含示例） |
| HTML 交付 | 仅用 `render_html.py` 渲染（`#f8f7f5` / `#1a1a2e` 浅色简报风） | 不应自造深色翻页幻灯片或其他替代样式 |
| 交付验证 | 每次修改后必须跑 `python3 scripts/verify.py`，全量通过 | 不应跳过验证或仅凭人眼判断 |
| 候选数据 | 每条候选必须含 `abstract` + `recommend` | 不应构建缺少必填字段的 candidates.jsonl |
| session.json | 仅本地使用，`.gitignore` 已排除 | 不应分享/提交到 Git/发送到任何服务器 |
| 样式修改 | 需要改样式时先问用户确认 | 不应擅自改动配色/布局/交互 |
| 适配流程 | 用户说「配置法律周报」→ 必须按适配向导 4 问引导 | 不应跳过适配向导给通用配置 |
| 内容发现路径 | 启动时检测双通道（微信读书登录态 → 元宝登录态），确定路径后明确告知用户 | 不应静默降级到 WebSearch 而不告知路径变化及影响 |
| 候选摘要 | 每条候选 `abstract` 必须非空，三级回退见 `references/curation-guide.md` | 不应产出 abstract 为空的候选条目 |
| 决策权边界 | 精选条目取舍、兴趣词表、评分阈值、信源增删、样式风格——**由用户决定** | 不应替用户决定这些；AI 给方案+风险，决策归人 |
| URL 完整性 | 入库前跑 `scripts/url_guard.py` 校验；对外展示 URL 必须完整（可点可复制） | 不应把 URL 截断后输出（`u[:90]` 之类）——截断链接被复制即成坏链接，且 IMA 会静默接收（坑 10） |
| IMA 来源白名单 | 入库前用 `url_guard.py --source` 校验；**知识库只收「法院公众号」分类下的公众号文章** | 不应让微博/政府网站/科技媒体等站外链接入库——AI+法律板块只进周报阅读区（坑 11） |
| 导入结果判定 | 逐条读 `data.results[url].ret_code` | 不应只看顶层 `code` 或整批计成功（坏链接 ret_code 也可能是 0） |

---

## 工作流

按下方「标准执行流程（Phase 0-6）」执行。

本 Skill 运行期不访问任何外部仓库，也不做上游更新检查。版本更新由安装脚本 `scripts/install.sh` 负责。

---

## 第一性原理

同一批法院公众号文章，走三层分流：

> **Tier 1 · 精读区**：k-NN 评分引擎挑 12 条精品（AI+法律 5 + 纯法律 7）→ 律师主动阅读
> **Tier 2 · 雷达区 + IMA**：低分≠消失，legal 未进精读的前 8 条进「其他领域速览」（雷达区）防闭门造车；score ≥ 7.0 的法院白名单源条目入库 IMA 做 RAG
> **Tier 3 · 噪音**：非 legal 源 + 非 court 源 + 未进 AI 精读的条目，自然落选

精读解决"本周重点看什么"，雷达区解决"执业圈外还有什么在动"，IMA 解决"以后能找到什么"。三层共享内容发现层，在评分环节分叉。

**核心交付模式**：「配置一次，每周自动推送」——依赖外部调度层（WorkBuddy Automation / GitHub Actions cron）定时触发。

---

## 分级架构

```
Level 0 · 5 分钟快速体验（零配置，零依赖）
  └─ 预置 10 条示范候选 → demo.py → 演示周报 MD+HTML

Level 1 · 纯评分引擎（零外部依赖）
  └─ 用户提供候选 URL 列表 → k-NN 评分排序 → 周报 MD+HTML

Level 2 · + IMA 知识库（需 IMA 账号）
  └─ Level 1 + ima_importer.py → 分类 → import_urls → 全量入库

Level 3 · + 自动发现（需微信读书账号 + 元宝账号）
  └─ 微信读书搜一搜（主）→ 元宝反查（补）双通道拉取五账号文章
```

---

## 快速开始

**生成演示周报**：在 WorkBuddy 对话中说「帮我用 legal-weekly-briefing 生成一份演示周报」。AI 自动运行 `demo.py`，生成 MD + HTML 两份文件。

**生成真实周报**：对话中说「帮我生成本周法律周报」。AI 自动搜索 → 构建候选 → 评分排序 → 交付。

**配置自己的周报**：对话中说「帮我配置法律周报」。AI 按适配向导引导你完成四问配置。

<details>
<summary>终端手动运行（备选）</summary>

```bash
cd ~/.workbuddy/skills/legal-weekly-briefing
python3 scripts/demo.py
```
</details>

---

## 标准执行流程（Phase 0-6）

> 2026-08-08 v3.2 重组：流程围绕 Phase 组织，每个 Phase 写清产出 + 跑哪个脚本 + 门禁不过怎么办。机械细节（摘要回退/精修五步/评分八判据/配置指南）全部下沉 references/。

### Phase 0 · 通道检测（强制，不可跳过）

Agent 必须先检测三层通道登录态，基于结果声明路径：

```
L1 微信读书 ✓ → Phase 1 (主通道，最佳质量)
L1 ✗ 且 L2 元宝 ✓ → Phase 1 (元宝补充通道)
L1/L2 ✗ → Agent 声明降级 → 跳过 Phase 1-2，走 WebSearch 构建候选
```

任一通道缺失时，在回复中明确声明降级路径及影响（链接可能来自转载站/摘要是搜索片段）。配置指引见 `references/weread-setup-guide.md` / `yuanbao-setup-guide.md`。

### Phase 1 · 通道登录态就绪

```bash
python3 scripts/weread_login.py          # L1 微信读书扫码，保存 ~/.config/weread_state.json
python3 scripts/yuanbao_login.py         # L2 元宝扫码，保存 ~/.config/yuanbao_state.json
```

### Phase 2 · 拉取五号文章

```bash
python3 scripts/fetch_weread_week.py --days 4        # → mp_articles_weread.json
python3 scripts/fetch_yuanbao_supplement.py          # → yuanbao_links.json
python3 scripts/merge_candidates.py                  # → candidates_merged.jsonl
```

> 🪟 **窗口为什么是 4 天**：若按每周两次（如周二、周五 9:00）调度，两次运行间隔
> 最长 = **4 天**（跨周末）。固定 3 天窗口会**漏掉第 4 天的文章**；4 天完整覆盖最长间隔。
> 多覆盖的 1 天属上期已抓范围，由 `import_ima.py` 的跨期去重兜底。更长的窗口会让
> 两期大幅重叠、抓取量翻倍，需避免。

> ⏱️ **运行预算**：`fetch_weread_week.py` 总运行通常数分钟（5 号 × 滚动加载 + 逐条取直链），视网络与文章量而定。外部调用（Bash timeout / 自动化调度）需给足预算（如 **≥300s**），否则脚本未跑完即被杀。脚本内部 `page.goto(timeout=30000)` 是导航超时（30s），与总预算无关。

### Phase 2.5 · AI+法律动态补充（防板块空置）

> ⚠️ L1/L2 只抓法院公众号，**AI+法律板块没有自动内容源**——不补这一步必空。
> 🌍 **国内外双源**：选 **5 条（3 国外 + 2 国内）**——国外领先国内半年到一年，看国外=预判国内走势。

**国外 3 条：可选用公开 AI 热点聚合池（`aihot.news`）**——替代裸 WebSearch 的随机发现（池子已经编辑精选 + 自带中文摘要，质量地板高）：

```bash
UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
# 法律关键词收窄，串行调用（可换 law / court / regulation 轮询补充）
curl -s --compressed -H "User-Agent: $UA" "https://aihot.news/api/v1/items?q=legal&limit=30"
```

- 从返回池挑 **3 条对律师有实务/监管意义的**（模型发布会占大头，无关条目跳过；FTC 调查、AI 立法、律所 AI 工具这类才是目标）
- 摘要直接用返回的中文 `summary`（稳定可用，不走三级回退）；字段映射见 `references/candidates-schema.md` 的「AI 热点聚合池」小节
- **池内法律相关条目不足时回退 WebSearch**（原英文 query 路径不变），并在回复中声明走了回退
- 调用约束：需带浏览器 User-Agent 并加 `--compressed`；该公开接口只返回最近 7 天的条目（与周报节奏匹配）；接口返回非 200、响应结构变化或条目不足时回退 WebSearch（不要自行猜测字段）

**国内 2 条：仍走 WebSearch**（法律大模型/司法智能化 query）——该聚合池对国内法律垂类覆盖不足。

- 与上期去重（池内条目有稳定 id/url，按 URL 字符串比对即可），`category: "ai-legal"`，features 四判据见 `feature-guide.md`（domestic_relevance：国外条目不因地域扣分）
- recommend 推荐 ≥30 字（硬门槛 ≥20 字）律师视角（国外条目写明"对国内律师的预演价值"），追加到 `candidates_merged.jsonl`

### Phase 3 · Agent 精修候选（内容质量核心环节，不可跳过）

> **本步是内容质量的核心环节**。跳过精修会同时出现 5 类问题（摘要文末片段/法条段、推荐理由全空、评分失真、非实务混入、跨期重复）。

**精修五步**：内容过滤 → 跨期去重 → 摘要修复 → 推荐理由 → 特征标注。完整操作规范、摘要三级回退、L1 digest 质量陷阱判断规则 → **`references/curation-guide.md`（必读）**。

**完成后立即跑阶段门禁**：
```bash
python3 scripts/verify.py --stage=candidates
# 期望: W1-W5 全通过。不过则按输出定位回修对应条目，不是整批返工。
```

### Phase 4 · 运行流水线 + 评分门禁

```bash
# Level 3 自动发现：输入 Phase 2 合并产出
PYTHONPATH=scripts python3 scripts/run_pipeline.py scripts/candidates_merged.jsonl
# Level 1 手动构建：输入 candidates.jsonl
PYTHONPATH=scripts python3 scripts/run_pipeline.py candidates.jsonl

python3 scripts/verify.py --stage=scoring
# 期望: 通过（评分回归默认跳过；维护者设 LEGAL_WEEKLY_EXPECT_REGRESSION=1 跑 6 样例）
```

流水线 Stage 5 自动完成三层分流：
- **路径1**：taxonomy 关键词命中 → 直接写入 `ima_import_queue.jsonl`
- **路径2**：启发式规则命中 → 直接写入 `ima_import_queue.jsonl`
- **路径3**：均不命中 → 写入 `needs_llm_classify.jsonl`（由 Phase 5 的 LLM 兜底分类后回填队列）

### Phase 5 · LLM 批量兜底分类（仅当 needs_llm_classify.jsonl 非空时触发）

读取该文件 → 一次性将全部待分类**标题 + digest（摘要）**传给 LLM → 按 taxonomy.yaml 映射 folder_id → 回填 `ima_import_queue.jsonl`。**完成后清空 needs_llm_classify.jsonl。**

> 🔴 **必须同时用 `digest` 字段判断，不能只看标题**。
> 🔴 **拿不准就留在 `needs_llm_classify.jsonl`，不要猜一个 folder 落进去**——None 留在队列里是**可见的**（I2 断言会报），错误分类落进错误文件夹是**静默的**。解析失败/不确定时，默认方向必须偏向"可见的未决"而不是"隐形的错位"。
> 法院公众号主流是**叙事型标题**（`家中下水道返污水 损失该由谁来赔？`、`快递丢失未保价，限额赔偿条款一定有效吗？`），
> 与标题做关键词匹配会漏掉大量条目——这正是它们落到这里的原因。
> 只看标题，LLM 同样判不出来，白跑一轮。`digest` 字段由 `import_one()` 写入，
> 是 LLM 唯一能拿到的正文信息，**判断"该归哪一类"和"该不该入库"都要用它**。
> （注意 `digest` 偶有跨文章污染，摘要实为同号另一篇文章内容——
> 特征：以 `点击查看原文` 开头 / 含 `■` / 含栏目导航文字。遇到时按标题判断，勿被带偏。）

> ⛔⛔ **回填只能写 `ima_import_queue.jsonl`，绝对不要写 `imported_cache.jsonl`。**
>
> `imported_cache.jsonl` 的语义是「**已成功导入 IMA 知识库**」，不是「已分类/已入队」。把回填结果写进去 = 伪造"已入库"身份，Phase 6 的 `filter_cached()` 会据此把真实待导入条目**静默跳过**，`import_ima.py` 打印「✅ 全部条目均已入库，无需导入」并 `exit 0`——**表面全绿，实际一条都没进库**（典型踩坑记录见 `references/ima-pitfalls.md`）。
>
> （历史说明：v3.5.2 曾要求回填写入 cache 以抑制 pipeline 重跑产生的重复 needs_llm，该结论**有误**，已于 v3.5.8 撤回。抑制重复应靠回填后**清空 needs_llm_classify.jsonl**，而非写 cache。）

```bash
wc -l scripts/needs_llm_classify.jsonl   # > 0 则执行 LLM 批量分类，然后清空
```

### Phase 6 · IMA 入库 + 交付门禁（强制执行）

`ima_import_queue.jsonl` 中所有条目必须实际导入 IMA 知识库：

1. 检查本地配置 `~/.config/legal-weekly/taxonomy.local.yaml` 的 `knowledge_base_id` ≠ 占位符（未配置时阻断；仓库版 `taxonomy.yaml` 恒为占位符，是打包安全设计）
2. 按 `folder_id` 分组，逐组调用 **ima-skill（OpenAPI）** 的 `import_urls`（单次 ≤10 条）——⚠️ 这里用 **OpenAPI 体系**凭证（`~/.config/ima/client_id` + `api_key`），ima-mcp 连接器是另一套 ID。执行统一走 `scripts/import_ima.py`（已封装 OpenAPI 调用）；若你本机另装了 ima 命令行工具，也可按其文档调用 `import_urls`
   - ⛔ **入库前先校验**（用 `scripts/import_ima.py`，已内置双重校验）：
     - ⚠️ **不要用 `url_guard.py --source --stdin < scripts/ima_import_queue.jsonl`**——该模式按「每行一个裸 URL」解析，喂 JSONL 队列会把整个 JSON 对象当 URL，全量误报 `URL 无域名`。它只适用于裸 URL 列表。字段级自检请用（仓库根目录执行）：
       ```bash
       PYTHONPATH=scripts python3 -c "import sys,json; sys.path.insert(0,'scripts'); from url_guard import check_entry
       [print(check_entry(json.loads(l)['url'], enforce_source=True), json.loads(l)['title'][:30]) for l in open('scripts/ima_import_queue.jsonl') if l.strip()]"
       ```
     - 两道门禁缺一不可：
     - **来源白名单**——非 `mp.weixin.qq.com` 一律拒绝。AI+法律板块的国外/国内科技媒体、微博、政府网站等**只进周报阅读区，不入知识库**（坑 11）
     - **URL 完整性**——截断链接（如 `sn` 不足 32 位）会被 IMA **静默接收**并生成空壳文档，服务端 ret_code 仍为 0，无任何失败信号（坑 10）
3. ⛔ **导入后必须回查 IMA 实存，不可只信脚本的"无需导入"输出**。判据：`search_knowledge` 逐条搜标题关键词，响应成功字段是 **`code`（=0）不是 `ret_code`**；MP 文章解析需数小时，刚导入后搜不到属正常，故**此步在导入前用于识破假跳过**（若导入前就搜不到、脚本却说"已入库"，就是 cache 污染）。命中污染的修复：备份 cache → 按 `article_key(url)` 剔除污染行 → 重跑 `import_ima.py`（成功后 `record_imported` 补写纯 URL 行，格式自愈）。
4. 导入成功 → 队列存档 `scripts/archive/ima_import_queue_<date>_done.jsonl` → 截断（清空）队列文件；**`imported_cache.jsonl` 保留**（它是跨期去重依据，不可清空）
5. 输出汇总：「已入库 X 条 / 跳过重复 Y 条 / 失败 Z 条」；**跳过重复 > 0 时必须说明是"真重复"还是"cache 污染"**

**交付前终检**：
```bash
python3 scripts/verify.py --stage=delivery   # G1-G9 全通过 → exit 0
python3 scripts/inspect_ima.py               # 静默失败巡检（见下）
```

**静默失败巡检（Phase 6 收尾，数秒完成，不阻断流程）**：

本 skill 的失败模式是**静默的**——文档落错文件夹不会报警，`needs_llm` 遗留一周也不会报警。所以已踩过的坑必须变成断言，让错误自己冒出来：

```bash
python3 scripts/inspect_ima.py            # 3 项断言，一行结论
python3 scripts/inspect_ima.py --verbose  # 逐项明细
```

| 断言 | 防什么 | 典型触发场景 |
|------|--------|-------------|
| I1 根目录散落 | 文档入库时 folder_id 为空 → 落在 KB 根目录 | taxonomy 配置前入库的历史遗留 |
| I2 `needs_llm` 非空 | Phase 5 兜底未执行或未清空 → 遗留到下轮 | 上期兜底未清空，直到下期巡检才发现 |
| I3 IMA 队列非空 | Phase 6 未收尾 → 队列堆积 | Phase 6 要求存档后截断 |

**退出码 0 = 全部正常，1 = 有告警**。有告警不阻断交付，但**必须在回复里报出**，处理方式见 `references/ima-pitfalls.md`。

> 设计原则：检查单 ≤7 项，只做最痛的；**能变成工具行为的就别写文档**。新增断言的门槛——该失败模式**踩过一次且可脚本化**。

**归档规则**：scripts/ 顶层只保留**最新一期**周报（`周报_*.md/html`，G8 校验对象 + 跨期去重基准），更早的周报与历史产物移入 `scripts/archive/`。

---

## 资源路由表

| 什么时候 | 读/跑哪个文件 |
|---------|--------------|
| Phase 0 通道配置 | `references/weread-setup-guide.md` / `yuanbao-setup-guide.md` |
| Phase 2.5 构建 AI 候选（字段契约/domestic_relevance 语义） | 读 `references/candidates-schema.md` |
| Phase 3 精修（摘要回退/质量陷阱/五步规范） | 读 `references/curation-guide.md` |
| Phase 3 特征标注（八判据/v3七维/AI四维取值） | 读 `references/feature-guide.md` |
| Phase 3 精修后（候选质量门禁 W1-W5） | 跑 `python3 scripts/verify.py --stage=candidates` |
| Phase 4 评分后（评分回归） | 跑 `python3 scripts/verify.py --stage=scoring` |
| Phase 6 交付前（HTML 产物门禁 G1-G9） | 跑 `python3 scripts/verify.py --stage=delivery` |
| Phase 6 收尾（静默失败巡检 I1-I3） | 跑 `python3 scripts/inspect_ima.py` |
| 周报加星评价（用户点星导出 → 入账/统计/分析） | 读 `references/star-rating-design.md`；`python3 scripts/star_ingest.py`（inbox→事件流/批次统计/训练集上调）；`python3 scripts/star_analyze.py`（样本≥10条且≥3期后生成分析报告） |
| Phase 6 IMA 入库（接入链路/分类规则/踩坑） | 读 `references/ima-level2-guide.md` / `references/ima-pitfalls.md` |
| 全库体检 / 存量坏条目排查（URL 截断、重复入库） | `python3 scripts/scan_kb_tree.py` → `python3 scripts/audit_kb_entries.py` → `python3 scripts/repair_kb_urls.py`（坑 10） |
| 单条 URL 完整性校验 | `python3 scripts/url_guard.py <url>` / `--self-test` |
| 加新号前探测可搜性（避免假 0 命中） | `python3 scripts/probe_account.py <号名>` / `--baseline` 对照组 / `--dump` 看栏目构成 |
| 用户说「配置法律周报」（4 问话术 + Level 引导 + 常见问题） | 读 `references/adaptation-wizard.md` |
| 自动化调度 / 门禁清单 / 评分维护 | `references/automation-setup.md` / `delivery-gate.md` / `评分体系维护指南.md` |

---

## 周报交付格式

标题: `# 法律周报 2026年X月X日-X月X日 · 第N期`

三板块（按评分降序）。**实际渲染为多行结构**（由 `run_pipeline.py` 生成，勿按单行格式理解）：

**精选区（AI+法律 / 纯法律）**——每个条目 5 个块：

```markdown
## AI + 法律

### 【9.4】加州 SB 574《法院 AI 保护法》通过州议会：律师 AI 核验/披露义务首次入法

📡 格局级 · websearch          ← 信号级别（1格局级/2应用落地级/3融资动态级）· 来源

加州参议院 SB 574 通过州议会…（摘要段，必须非空）

💡 对国内律师的预演价值：…（推荐理由，推荐 ≥30 字，硬门槛 ≥20 字）

🔗 https://…

---

## 纯法律

### 【9.3】吴文俊：新职伤与第三人侵权责任竞合时的司法裁判规则

📂 上海二中院 · 侵权           ← 来源 · 领域标签（纯法律板块无 📡）

（摘要段）…（推荐理由 💡）…（🔗 URL）…
```

**雷达区（其他领域速览）**——每个条目只 3 个块（无摘要/推荐理由/信号级别）：

```markdown
## 其他领域速览（雷达区）

### 【8.4】新内幕交易司法解释条文解读 | 新法探究

📂 上海二中院                  ← 仅来源

🔗 http://mp.weixin.qq.com/…
```

页脚：引擎版本（k-NN 评分引擎 v3.0）+ 双管道分流说明 + 免责声明。

**格式校验**：交付前跑 `node scripts/validate-weekly-output.mjs <周报.md>`——精选区查摘要/💡/📡（AI）/📂（纯法律），雷达区查 📂，条数查 12+8。

---

## 交付门禁

> 完整门禁清单、四条铁律、违规案例 → `references/delivery-gate.md`

| 编号 | 检查项 | 级别 | 说明 |
|------|--------|------|------|
| G1 | `render_html.py` 存在且可导入 | P0 | 文件缺失即阻塞 |
| G2 | 模板风格 = `#f8f7f5` + `#1a1a2e`，无翻页 JS | P0 | 样式不符即阻塞 |
| G3 | 模板含 `abstract`/`recommend`/加星导出闭环（fav-btn + data-url-key + 复制加星清单） | P0 | 缺字段即阻塞 |
| G4 | `demo.py` 候选含 `abstract`/`recommend` | P0 | 示范数据不完整即阻塞 |
| G5 | `run_pipeline.py` 含 HTML 渲染步骤 | P0 | 流水线缺步骤即阻塞 |
| G6 | `taxonomy.yaml` 的 `knowledge_base_id` 非作者/他人 KB | P0 | 作者 KB → 阻断；占位符 → 警告 |
| G7 | `render_html.py` 的 `radar_score_ceiling` 从 `settings.yaml` 读取 | P0 | 硬编码 → 阻塞 |
| G8 | `validate-weekly-output.mjs` 对最新真实周报跑输出格式硬规则（12 条/摘要/💡/📡/📂） | P0 | validator exit ≠0 → 阻塞 |
| G9 | 期号参数化生效性：合成探针池 + 远期期号 `1999-01-02` 跑一次，断言 MD 标题与 HTML `VOL.*` 标号均等于该期号、且产物无今日日期泄漏（3 种日期写法都查） | P0 | 存在残留 `date.today()` → 阻塞 |

```bash
python3 scripts/verify.py                    # 全量（= 三 stage 连跑）
python3 scripts/verify.py --stage=delivery   # 仅交付门禁
# 期望: 全通过 / 0 失败 → exit code 0
```

> **缺件约定**：G2/G3、G4、G5、G7 的检查对象**若不在当前环境**，对应检查项逐项打印 `(跳过)` 并**仍计入总数**——绝不从总数里静默消失（G2/G3 共 6 项）；G6 缺 `taxonomy.yaml`、G9 沙箱缺件或探针未产出时同样按项 `(跳过)` 计入（G6 1 项、G9 3 项）；G8 缺输出校验器（`validate-weekly-output.mjs`）时「G8-输出校验器存在」直接记失败（仍计 17 项）。
> 反面教材：若检查对象缺件时整项静默消失，例如漏部署 `demo.py` 导致 G4 因「文件存在才检查」的守卫而蒸发，总数 17 → 16，**两端都显示 `0 失败`**，只看结论根本发现不了（门禁未完成 ≠ 判定不通过，且更隐蔽）。
> 判据：`--stage=delivery` 的期望总数**恒为 17 项**。见到 `(跳过)` 行先看原因：`G8-输出格式校验(跳过)`（无真实周报产物）属正常——尚未生成周报时该项本就无校验对象；其余 `(跳过)` = 该环境缺件，先确认「是有意不部署，还是漏传」。多项 `(跳过)` 时即使显示 `0 失败`、exit 0，也只代表没有失败项，不能当作全量通过。

---

## 外部依赖与安全

| 依赖 | 说明 |
|------|------|
| 微信读书账号 | L1 主通道，`weread_login.py` 扫码（无需会员） |
| 腾讯元宝账号 | L2 补充通道，`yuanbao_login.py` 扫码 |
| IMA OpenAPI 凭证 | `~/.config/ima/client_id` + `api_key` |
| 公开 AI 热点聚合 API（可选） | Phase 2.5 国外条目补充：仅匿名 GET 带法律关键词（`aihot.news/api/v1/items`），不发送任何凭证或用户数据；不可用则回退 WebSearch |
| pyyaml / Python 3.9+ | 脚本运行环境（pyyaml 可选，缺失时用内置默认值） |

**安全红线**：登录态文件（`weread_state.json` / `yuanbao_state.json` / IMA 凭证 / `config/.env`）仅本地存储，**绝对不要分享或提交到 Git**（`.gitignore` 已排除）。IMA 知识库是你自己的 KB。**数据流向**：仅在显式启用相应功能时，向微信读书（搜一搜）、腾讯元宝（反查补链）与 IMA OpenAPI 发送必要字段（公众号名/标题/URL/摘要）；Phase 2.5 可选的公开 AI 热点聚合 API 只收关键词、不收凭证与用户数据；无其他遥测或外发。

---

## References 索引
| 文件 | 内容 |
|------|------|
| [`references/curation-guide.md`](references/curation-guide.md) | 候选精修手册（摘要三级回退 + L1 digest 质量陷阱 + recommend 纪律 + 精修五步） |
| [`references/feature-guide.md`](references/feature-guide.md) | 特征标注（v3 七维 + AI 四维 + 老四维兼容 + 维护者评分八判据） |
| [`references/candidates-schema.md`](references/candidates-schema.md) | 候选中间产物字段契约（8 字段，含 category；domestic_relevance 扩展语义） |
| [`references/评分体系维护指南.md`](references/评分体系维护指南.md) | 评分标准怎么来（人机协作标注法）+ 加新号/校准操作清单 |
| [`references/adaptation-wizard.md`](references/adaptation-wizard.md) | 适配向导 4 问流程 + 配置指南（零基础版）+ 常见问题 |
| [`references/ima-level2-guide.md`](references/ima-level2-guide.md) | IMA Level 2 完整指南（接入链路 + 分类规则 + 踩坑表） |
| [`references/ima-pitfalls.md`](references/ima-pitfalls.md) | IMA 接入踩坑卡（13 坑速查 + 接入链路图） |
| [`references/_DEPRECATED_mp-setup-guide.md`](references/_DEPRECATED_mp-setup-guide.md) | ~~MP 自动发现完整配置~~ **⚠️ DEPRECATED 2026-07-29**（文件名已加前缀，防误读） |
| [`references/weread-setup-guide.md`](references/weread-setup-guide.md) | 微信读书搜一搜配置（主通道：登录/抓取/登录态管理/常见失败） |
| [`references/yuanbao-setup-guide.md`](references/yuanbao-setup-guide.md) | 元宝反查配置（补充通道：登录/反查/合并/常见失败） |
| [`references/delivery-gate.md`](references/delivery-gate.md) | 交付门禁卡（交付 17 项 / 全量默认 23 项，维护者开回归 29 项 + 铁律 + 违规案例） |
| [`references/star-rating-design.md`](references/star-rating-design.md) | 周报加星评价设计（Star Rating v1：点星导出→入账→批次统计→训练集上调→分析） |
| [`references/version-history.md`](references/version-history.md) | 版本历史（v3.5.12 起从 SKILL.md 迁出） |
| [`references/automation-setup.md`](references/automation-setup.md) | 自动化调度配置（WorkBuddy / GitHub / cron） |
| [`references/新渠道内容质量解决方案.md`](references/新渠道内容质量解决方案.md) | 工程复盘（历史快照）：新通道内容质量对比分析（为什么 Agent 精修不可跳过） |
| [`references/全方位测试报告-2026-08-01.md`](references/全方位测试报告-2026-08-01.md) | 工程复盘（历史快照）：2026-08-01 全自动实测事故报告 |

---

## 打包结构（核心结构节选，完整文件清单以仓库为准）

```
legal-weekly-briefing/
├── SKILL.md            ← 本文件
├── README.md / LICENSE ← 使用说明 / CC BY-SA 4.0
├── scripts/            ← 评分引擎 + 流水线 + 渲染 + 验证
├── assets/config/      ← settings.yaml / sources.yaml / taxonomy.yaml
├── assets/data/        ← 训练集格式示例（合成） + 回归用例
├── assets/showcase/    ← 展示截图
├── fixtures/           ← 示例候选 / 分类回归样例
└── references/         ← 详细指南（16 个文件：12 个用户指南 + 2 个工程复盘（历史快照） + star-rating-design.md / version-history.md，索引见上）
```

## 加载顺序建议

本 skill 采用渐进式披露（Progressive Disclosure），按需提供信息。不要一次性读完所有 references——按以下顺序加载：

1. **先读完 `SKILL.md`（本文件）**了解 Phase 0-6 骨架和全局禁令
2. **判断任务类型**：
   - 生成演示周报 → 直接跑 `demo.py`，**不需要读 references**
   - 生成真实周报 → 按 Phase 逐步加载对应 reference（见下方路由）
   - 配置周报 → 读 `references/adaptation-wizard.md`
3. **按 Phase 加载 reference**：
   - Phase 0 通道检测 → 读 `references/weread-setup-guide.md` / `yuanbao-setup-guide.md`
   - Phase 2.5 AI 候选构建 → 读 `references/candidates-schema.md`
   - Phase 3 精修 → 读 `references/curation-guide.md`（必读，含摘要三级回退 + L1 digest 质量陷阱）
   - Phase 3 特征标注 → 读 `references/feature-guide.md`
   - Phase 6 IMA 入库 → 读 `references/ima-level2-guide.md` / `ima-pitfalls.md`
4. **交付前**：
   - 跑 `python3 scripts/verify.py`（全量三段门禁）
   - 跑 `node scripts/validate-weekly-output.mjs <周报.md>`（输出格式校验）
   - 读 `references/ima-pitfalls.md` 查已知问题与降级方案

**核心原则**：SKILL.md 是索引，references/ 是操作手册。按需加载，不要全读。

---

## Rationalizations

1. **分级架构**：四级独立运行，上层依赖下层，降低开源用户门槛
2. **k-NN 选型**：7+1 维特征向量可解释（法律七维评分 + 雷达区视野提醒），训练数据可替换，降级不崩
3. **IMA 独立管道**：周报精选 ≠ IMA 全量，各自优化目标不同
4. **双通道 + WebSearch 兜底**：微信读书搜一搜（mp 直链，主）+ 元宝反查（本号原文，补），L1/L2 全挂时降级 WebSearch 构建候选；2026-07-29 微信关闭 MP 跨号接口后确立，更早的 MP 通道已归档（见 `references/_DEPRECATED_mp-setup-guide.md`）
5. **门禁驱动**：verify.py 三段 stage（candidates/scoring/delivery）保证各阶段质量前置拦截，评分回归测试 ≠ 交付质量保证
6. **两段式重组（v3.2）**：SKILL.md 只留 Phase 骨架 + 路由表，机械细节下沉 references/——主文档只留骨架 + 资源路由表

完整版本历史见 [references/version-history.md](references/version-history.md)。
