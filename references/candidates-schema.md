# 候选中间产物字段契约 · Candidates Schema

> **何时读这个文件**：Phase 2.5 构建 AI+法律候选、Phase 3 精修候选时，需要确认字段语义和取值范围。
> **本文件定位**：`candidates_merged.jsonl` / `candidates.jsonl` 的字段契约——每个字段的语义、取值范围、必填性，以及容易踩的语义陷阱。

---

## 产物文件

| 文件 | 产出阶段 | 说明 |
|------|---------|------|
| `mp_articles_weread.json` | Phase 2 | L1 微信读书原始抓取（5 字段：title/url/publish_time/digest/_source） |
| `yuanbao_links.json` | Phase 2 | L2 元宝反查的本号原文直链 |
| `candidates_merged.jsonl` | Phase 2 末 | L1+L2 合并产物，**pipeline 的实际输入** |
| `candidates.jsonl` | Level 1 手动 | WebSearch/手动构建时的输入，字段契约相同 |

---

## 字段契约（8 字段，含 category）

| 字段 | 类型 | 必填 | 语义 | 取值约束 |
|------|------|:----:|------|---------|
| `title` | string | ✅ | 文章标题 | 原文标题，不改写 |
| `url` | string | ✅ | 文章链接 | mp.weixin.qq.com 原文直链优先；转载站链接需标注 `_source` |
| `publish_time` | string | ✅ | 发布时间 | ISO 格式或 "YYYY-MM-DD" |
| `digest` | string | ✅ | 内容摘要 | 非空、≥20 字；三级回退规则见 `curation-guide.md`；**不得以文末特征词（来稿/投稿/关注等）或《法条名》第X条开头** |
| `recommend` | string | ✅ | 推荐理由 | 非空、≥30 字（硬门槛 ≥20 字，推荐 ≥30 字）；律师视角实务价值（裁判规则/举证要点/抗辩思路/调解策略）；**写不出 = 这条不该进精选** |
| `features` | object | ✅ | 特征向量 | 非空 dict；法律条目 7 维 / AI 条目 4 维，取值见下表 |
| `_source` | string | ✅ | 来源账号/通道 | 抓取写入的是**公众号名**（如 `山东高法`），手工候选可用通道标识（`weread` / `yuanbao` / `websearch` / `ai-pool` / `manual`）；`category` 另列（见下节） |
| `category` | string | 可选（`ai-legal` 必填） | 板块 | `legal`（纯法律，7 维）或 `ai-legal`（AI+法律，4 维）；`legal` 可省略，缺省按 `legal` 处理 |

> ⚠️ 字段名是 `digest` 不是 `abstract`——pipeline 内部统一为 `abstract` 渲染，但候选 JSONL 层用 `digest`。verify.py W4 两个字段都查（`digest` or `abstract`）。

---

## AI 热点聚合池源字段映射（`_source: "ai-pool"`，可选国外源）

Phase 2.5 国外条目的可选来源（公开 AI 热点聚合池，匿名只读接口，见 SKILL.md Phase 2.5；不可用时回退 WebSearch）。`GET https://aihot.news/api/v1/items?q=<词>&limit=30`（需 `--compressed` 与浏览器 User-Agent）返回的 `items[]` 元素 → 候选字段映射：

| 聚合池字段 | → 候选字段 | 说明 |
|---|---|---|
| `title`（中文） | `title` | 直接用，不改写；`originalTitle` 为外文原标题，可忽略 |
| `links.original` | `url` | **原样保留完整 URL**（非 mp 链接，只进周报阅读区，不入 IMA——坑 11 规则不变）；`links.aihot` 是聚合页链接，不选 |
| `publishedAt`（ISO UTC） | `publish_time` | 转 `YYYY-MM-DD` |
| `summary`（中文，LLM 预生成） | `digest` | 直接可用；⚠️ 它是二手摘要，周报若需引用具体表述须回 `url` 核对原文 |
| `source.name`（如 OpenAI Blog） | — | 记入周报条目的来源行，不写 `_source`（`_source` 恒为 `ai-pool`） |

约束：调用须带浏览器 User-Agent 与 `--compressed`；`q` ≥2 字符；只返回最近 7 天；串行调用不并发猛拉；接口不可用或响应结构变化时回退 WebSearch。

---

## features 取值约束

### 法律条目（category = "legal"，7 维）

| 维度 | 取值 | 类型 |
|------|:----:|------|
| `case_density` | 1-3 | int |
| `norm_anchoring` | 1-3 | int |
| `actionability` | 1-3 | int |
| `author_empirical_depth` | 1-3 | int |
| `framework_quality` | 1-3 | int |
| `relevance_halflife` | 1-3 | int |
| `jurisdictional_proximity` | 0/1 | int |

各维度语义和评分锚定 → `feature-guide.md` 第一部分。

### AI+法律条目（category = "ai-legal"，4 维）

| 维度 | 取值 | 类型 |
|------|:----:|------|
| `signal_strength` | 1-3 | int |
| `depth` | 1-3 | int |
| `relevance` | 1-3 | int |
| `domestic_relevance` | 0/1 | int |

> ⚠️ **domestic_relevance 语义陷阱（2026-08-07 扩展）**：原义"国内可借鉴"。但国外领先动态对国内律师是**前瞻借鉴**（预演国内半年后场景），因此国外条目**不因地域扣分**——有前瞻借鉴价值即标 1，纯无关国外资讯才标 0。不要因为一条是国外动态就标 0。

---

## category 字段（顶层，非 features 内）

| 取值 | 说明 |
|------|------|
| `legal` | 纯法律条目，走 7 维评分 |
| `ai-legal` | AI+法律条目，走 4 维评分 |

---

## 质量门禁对应关系

verify.py `--stage=candidates` 的 W4 检查项与本契约的映射：

| 检查项 | 对应字段 | 规则 |
|--------|---------|------|
| 低质摘要 | `digest` | <20 字 或以文末特征词/《法条名》第X条开头 |
| 缺推荐理由 | `recommend` | <20 字（硬门槛；推荐 ≥30 字，<30 字应补写） |
| 缺特征标注 | `features` | 空 dict |
