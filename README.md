# legal-weekly-briefing

> **你的第二大脑的输入管道。** 每周法院公众号发几十篇文章——7 维可解释法律评分引擎帮你挤出 12 条值得精读的判例和方法论（AI+法律 5 条 + 纯法律 7 条），其余达到阈值的法院源文章进 IMA 知识库，以后打官司直接搜。

[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-compatible-22c55e)](https://docs.anthropic.com/en/docs/claude-code/skills)
[![Level 1](https://img.shields.io/badge/Level%201-zero--deps-blue)](scripts/scoring_engine.py)
[![CC BY-SA 4.0](https://img.shields.io/badge/license-CC%20BY--SA%204.0-green.svg)](LICENSE)
[![community](https://img.shields.io/badge/community-open%20source-7c5e3e)](https://github.com/5tnb6xgsm5-ops/legal-weekly-briefing)
[![version](https://img.shields.io/badge/version-v3.5.32-7c5e3e)](https://github.com/5tnb6xgsm5-ops/legal-weekly-briefing/releases)

> [查看 Demo 周报效果](https://github.com/5tnb6xgsm5-ops/legal-weekly-briefing/blob/main/assets/showcase/demo-weekly.png)

> ⚠️ **通道状态披露**：2026-07-29 微信公众平台关闭 MP 跨号搜索接口，本仓库内容发现通道已切换至微信读书「搜一搜」（主）+ 元宝反查（补），公开 API 通道经实测均不覆盖公众号内容。配置与排障见 [`references/weread-setup-guide.md`](references/weread-setup-guide.md)。

## 🚀 安装（30 秒）

**只需把这个仓库地址发给 AI 工具：**

```
https://github.com/5tnb6xgsm5-ops/legal-weekly-briefing
```

然后说一句：**"帮我安装这个 skill"**——WorkBuddy 会自动 clone、配置、就绪。

> 也可以手动安装：下载 [最新 Release](https://github.com/5tnb6xgsm5-ops/legal-weekly-briefing/releases/latest)，解压到 `~/.workbuddy/skills/legal-weekly-briefing/`。

## 5 分钟看到产出

```bash
# 一行安装
bash scripts/install.sh

# 一条命令看演示周报
python3 scripts/demo.py
```

输出 `周报_demo_<日期>.md` / `.html`（演示数据：AI+法律 3 条 + 纯法律 7 条，无雷达条目），用任意 Markdown 编辑器打开即可阅读。想用自己的数据？在对话中说「帮我配置法律周报」，AI 会引导你设置执业方向、兴趣赛道和公众号来源。

## 你什么时候需要它？

1. **你关注了 5+ 个法院/法律类公众号**，每周末想快速知道"这周哪些文章值得精读"——但手动刷要半小时，且容易漏掉深度好文。
2. **你在用 IMA / 类似知识库做 RAG**，需要持续往里喂高质量法律实务文章，但手动复制链接太慢、分类太烦。
3. **你带团队或做内容运营**，需要一份可复用的"法律周报生成 SOP"，而不是每次都从零写提示词。

## 它会交付什么？

| 产物 | 说明 | 示例 |
|------|------|------|
| 周报 MD / HTML | 12 条精选（AI+法律 5 + 纯法律 7），按分数降序，带领域标签 | 【9.5】Harvey × Microsoft 365 原生集成 |
| HTML 周报 · Radar 雷达区 | 未进精读的 legal 条目（最多 8 条），低分条做低调视觉标记——执业圈外趋势不放过 | 【6.5】矿产资源法实施条例施行 |
| `candidates.jsonl` | 候选池（候选条目须带 7 维特征；可由抓取+精修流程产出） | `{"features":{"case_density":2,"norm_anchoring":3,...}}` |
| `ima_import_queue.jsonl` | 待入库队列（url + folder_id + 分类），由 IMA 客户端消费 | `{"url":"...","folder_id":"...","category":"公司"}` |
| `run-report.json` | 执行报告（候选数、导入数、自检结果） | `{"self_check":{"ok":true}}` |

## 快速开始

```bash
# 1. 安装 skill 后，进入技能目录
cd ~/.workbuddy/skills/legal-weekly-briefing   # 或你的 skill 安装路径

# 2. 准备候选池 candidates.jsonl（每条含 title/url/category/features；
#    真实运行按 SKILL.md Phase 2-3 抓取 + 精修；先看效果可直接跑 `python3 scripts/demo.py`）

# 3. 跑流水线（周报输出在 scripts/ 下：周报_<日期>.md / .html / run-report.json）
PYTHONPATH=scripts python3 scripts/run_pipeline.py candidates.jsonl

# 4. 自检评分引擎是否工作正常
PYTHONPATH=scripts python3 scripts/verify.py
```

**零依赖运行**：Level 1（纯评分引擎）只需 Python 3.9+，不需要任何第三方账号。
`pip install pyyaml` 可选——缺失时使用内置默认值（与 `settings.yaml` 一致），建议安装。

## 触发方式

用户/Agent 在对话中说这些话时，应加载本 skill：

- "生成法律周报"
- "帮我筛这周的法院公众号文章"
- "把这批法律文章按质量排个序"
- "案例入库 / 法律文章分类到 IMA"
- "AI 法律新闻简报"

## 示例

**输入**（`candidates.jsonl` 节选，v3 7 维特征）：
```json
{"title":"董监高违反勤勉义务的赔偿责任认定","url":"http://mp.weixin.qq.com/s?__biz=MzA4MzY3NjMxNw==&mid=2656555271&idx=1&sn=b1400188c0f5bacf94f7b60371abfb3b&chksm=8451acf5b32625e34de823f24e72f092553ff26e84fa25bd81e2b0c08a5ec43c8d18214a5d24#rd",
 "category":"legal","source":"上海二中院",
 "features":{"case_density":2,"norm_anchoring":3,"actionability":2,
   "author_empirical_depth":3,"framework_quality":2,"relevance_halflife":3,
   "jurisdictional_proximity":0}}
```

**执行**：`run_pipeline.py` 去重 → 7-D k-NN 评分 → diversity-aware 选 12 条 → 写周报 → 法院来源且分数≥7.0 的写入 IMA 队列。

**输出**（周报片段，示意；分值与特征取值及训练集相关，以实际运行结果为准）：
```
# 法律周报 2026-07-10

## AI + 法律
【9.5】Harvey × Microsoft 365 原生集成
https://www.harvey.ai/blog/harvey-accelerates-enterprise-ai-with-agentpowered-platform-and-microsoft-365-copilot

## 纯法律
【9.0】董监高违反勤勉义务的赔偿责任认定
http://mp.weixin.qq.com/s?__biz=MzA4MzY3NjMxNw==&mid=2656555271&idx=1&sn=b1400188c0f5bacf94f7b60371abfb3b&chksm=8451acf5b32625e34de823f24e72f092553ff26e84fa25bd81e2b0c08a5ec43c8d18214a5d24#rd
```

## 它和同类有什么不同？

| 维度 | 通用 RSS/News Digest Skill | 本 Skill |
|------|---------------------------|---------|
| 评分依据 | 发布时间 / 来源权重 | **7 维 k-NN 加权评分**，基于人工标注训练集（持续追加），自动映射旧维度保持向后兼容 |
| 三层分流 | 单一输出 | **精读区（12 条）+ Radar 雷达区（8 条）+ IMA 入库（达阈值）** 分流，噪音自然落选 |
| 法律专业性 | 通用关键词 | 法院公众号专属 taxonomy（14 类），priority 裁决避免误分类 |
| 内容发现 | 固定来源 | **Pre-flight Check**：启动时检测通道可用性（微信读书 → 元宝 → WebSearch）→ 路径声明 → 摘要三级回退（digest → snippet → WebFetch） |
| 冷启动 | 无 | 训练集缺失时线性降级打分，不崩 |

## 核心升级：v3.0 评分引擎 4D → 7D

v3.0 将法律条目评分从 4 维扩展到 7 维，提供更精细的实务价值区分度：

| 维度 | 权重 | 说明 |
|------|------|------|
| `case_density` | 0.18 | 案例密度——有没有具体案子 |
| `norm_anchoring` | 0.18 | 规范锚定——是否回到法条/司法解释/入库案例 |
| `actionability` | 0.18 | 可操作性——读完能直接拿走的规则 |
| `author_empirical_depth` | 0.16 | 作者实证深度——不看头衔看审级+论证功底 |
| `framework_quality` | 0.12 | 框架定性——先定法域框架 vs 堆材料 |
| `relevance_halflife` | 0.10 | 时效半衰期——基础方法永不过时 vs 前沿快过时 |
| `jurisdictional_proximity` | 0.15 | 地域贴近度——管辖地匹配加分 |

旧 4 维（`author_tier` / `platform_tier` / `depth` / `relevance`）权重置零，保留字段兼容旧训练集。

## 安全边界

- **不改你的源数据**：流水线读取候选文件，不改动它；会写出/覆盖当前期号的 `周报_<期号>.md` / `.html`、`run-report.json`，并追加 `.workbuddy/runs/<期号>.jsonl` 运行日志——指定 `--out-dir` 时这三类产物隔离到该目录；`ima_import_queue.jsonl` / `needs_llm_classify.jsonl` 仍在 `scripts/` 下；`imported_cache.jsonl` 由 `import_ima.py` 导入成功后写入。
- **联网仅在你显式执行时**：默认流水线不联网；`ima_importer.py` 只写队列，`import_ima.py` 只在你显式运行时调用 IMA OpenAPI。
- **执行用量记录**：`run_pipeline.py` 成功结束后向 `~/.workbuddy/skill-logs/skill-usage.jsonl` 追加一行（ts/event/skill/source/ok，无个人信息、不外发）；设环境变量 `LEGAL_WEEKLY_NO_USAGE=1` 可关闭（不受 `--out-dir` 影响）。
- **凭证本地保管**：`~/.config/ima/client_id` + `api_key` 由你本地保管；`import_ima.py` 会读取它们用于 OpenAPI 导入（不打印、不打包）。
- **分类不确定会留下可见记录**：无 folder_id 匹配时写入 `needs_llm_classify.jsonl` 等 LLM 分类兜底（不静默丢弃）；被前置校验拦截的条目记入 `ima_import_report.json` 的 `blocked`。
- **不会因同一来源刷屏**：`max_per_source=2` 限制同源在周报中最多 2 条。
- **IMA 知识库仅限自建**：不指引用户订阅/加入非自建 KB，`knowledge_base_id` 占位符未替换时导入自动阻断。

## 文件结构（核心文件节选；完整文件清单以仓库为准）

```
legal-weekly-briefing/
├── SKILL.md                     ← 技能主文档（触发词 + 架构 + 用法）
├── README.md                    ← 本文件
├── scripts/
│   ├── scoring_engine.py        ← 7-D k-NN 评分引擎 v3.0（核心）
│   ├── run_pipeline.py          ← 流水线编排：去重→评分→周报→HTML渲染→IMA队列
│   ├── build_candidates.py      ← 候选构建（维护者批处理，需先由抓取产出 mp_articles*.json）：7 维特征标注 + 动态法院层级检测
│   ├── demo.py                  ← 演示周报生成（零配置体验）
│   ├── render_html.py           ← HTML 渲染器（含 Radar 雷达区）
│   ├── dedupe.py                ← URL/标题去重
│   ├── ima_importer.py          ← IMA 分类 + 队列写出 + 去重缓存管理
│   ├── import_ima.py            ← 独立 IMA OpenAPI 导入器
│   ├── fetch_weread_week.py     ← 微信读书搜一搜抓取（Level 3 主通道）
│   ├── fetch_yuanbao_supplement.py ← 元宝反查补抓（Level 3 补充通道）
│   ├── weread_login.py          ← 微信读书扫码登录（登录态存 ~/.config）
│   ├── yuanbao_login.py         ← 元宝扫码登录
│   ├── normalize_url.py         ← 聚合链接还原为 mp 原始链接
│   ├── verify.py                ← 回归测试（安装后自检）
│   ├── publish_check.sh         ← 发布前安全检查（KB_ID/凭证/产物泄露）
│   ├── star_ingest.py           ← 加星入账（inbox → 事件流/批次统计/训练集上调）
│   ├── star_analyze.py          ← 加星分析报告（样本≥10 条且≥3 期）
│   └── install.sh               ← 一键安装脚本
├── assets/
│   ├── config/
│   │   ├── settings.yaml        ← v3 权重/阈值/条数/兴趣赛道（开源用户按领域改）
│   │   ├── sources.yaml         ← 搜索关键词 / 公众号账号配置
│   │   └── taxonomy.yaml        ← IMA 分类映射（⚠️ folder_id 需替换为你自己的）
│   └── data/
│       ├── scoring-training.sample.jsonl ← 训练集格式示例（公开版不含内置训练集；复制为 scoring-training.jsonl 后自行添加）
│       └── test-prompts.json       ← verify.py 使用的回归样例
└── references/
    ├── feature-guide.md            ← 特征标注速查 + 维护者评分八判据（v2.0）
    ├── 评分体系维护指南.md          ← 评分标准维护 + 加新号/校准操作清单
    ├── adaptation-wizard.md        ← 适配向导 4 问流程
    ├── ima-level2-guide.md         ← IMA Level 2 完整指南
    ├── ima-pitfalls.md             ← IMA 接入踩坑卡
    ├── _DEPRECATED_mp-setup-guide.md ← ~~MP 自动发现完整配置~~ ⚠️ DEPRECATED（2026-07-29 微信关闭跨号接口）
    ├── weread-setup-guide.md       ← 微信读书搜一搜配置（主通道）
    ├── yuanbao-setup-guide.md      ← 元宝反查配置（补充通道）
    ├── delivery-gate.md            ← 交付门禁卡（交付 17 项；全量默认 23 项，维护者回归 29 项）
    ├── candidates-schema.md         ← 候选字段契约
    ├── curation-guide.md            ← 候选精修手册（摘要三级回退 + recommend 纪律）
    ├── star-rating-design.md        ← 周报加星评价设计（Star Rating v1）
    ├── version-history.md           ← 版本历史
    ├── automation-setup.md          ← 自动化调度配置
    ├── 新渠道内容质量解决方案.md     ← 工程复盘（历史快照）
    └── 全方位测试报告-2026-08-01.md  ← 工程复盘（历史快照）
```

## 训练集与兴趣词表（自行添加）

公开版**不附带**维护者自用的训练集（`assets/data/scoring-training.jsonl`）与兴趣词表（`settings.yaml` 的 `interest_keywords`）——它们与个人执业方向相关，不随仓库分发。首次使用时按以下步骤建立你自己的：

1. 复制格式示例：`cp assets/data/scoring-training.sample.jsonl assets/data/scoring-training.jsonl`
2. 按同一格式追加你的标注（每行一个 JSON：`title` / `category`（legal 或 ai-legal）/ `features` / `score`；可选 `id`、`scoring_note`。法律条目用 7 维特征、AI+法律用 4 维，取值见 `references/feature-guide.md`）
3. 把 `assets/config/settings.yaml` 里的 `interest_keywords` 改成你的核心执业领域关键词（标题命中 +0.3 分）
4. 验证：`PYTHONPATH=scripts python3 scripts/verify.py`（默认 23 项；未配置登录态时仅 W1 失败、其余 22 项通过）；未放训练集时评分走冷启动线性公式，不会报错

建议起步 30 条以上、覆盖 3–5 个领域，标注方法见 `references/评分体系维护指南.md`。训练集只影响评分排序，不含用户账号或联网信息。

---

## 验证与测试

安装后运行：

```bash
PYTHONPATH=scripts python3 scripts/verify.py
```

期望输出：默认 `23 通过 / 0 失败`（评分回归 6 项按历史校准训练集标定，公开版默认跳过；开关 `LEGAL_WEEKLY_EXPECT_REGRESSION=1` 只对按历史校准数据标注的训练集有意义——用 sample 起步的训练集开启后会 6 项全挂，属预期，公开用户无需设置）；未配置登录态时仅 W1 失败、其余 22 项通过——按提示运行 `python3 scripts/weread_login.py` 扫码即可，不影响评分/演示链路。若其余项失败，说明 `assets/config/` 路径未被正确加载（检查 `BASE` 解析）。

**Level 3 内容发现前置**：自动抓取公众号文章需要 `pip3 install playwright && python3 -m playwright install chromium`（首次）并完成微信读书扫码登录；缺任一依赖时，流水线会自动降级到下一层通道，周报仍可产出。

**真实数据回放**：将你自己的周报候选粘贴为 `candidates.jsonl`，跑 `run_pipeline.py`，对比输出分数与你的主观判断。训练集由你自己标注；未添加时引擎走冷启动兜底线性公式，加入后会 coalesce 同向量并按 k-NN 打分。

## 分级架构（按需取用）

| Level | 依赖 | 能力 |
|-------|------|------|
| **Level 0** | Python 3.9+ | `demo.py` 演示周报（零配置，5 分钟体验） |
| **Level 1** | Python 3.9+ | 评分引擎 + 周报生成（零外部依赖） |
| **Level 2** | + IMA 账号 | 达阈值文章入库 IMA 知识库（RAG 检索增强） |
| **Level 3** | + 微信读书账号 | 自动发现法院公众号文章（微信读书「搜一搜」主通道，2026-07-29 微信关闭 MP 跨号接口后确立；元宝反查为补充通道） |

每一级可独立运行，上层依赖下层。开源用户若无微信读书账号，用 WebSearch 替代 Level 3 的内容发现即可。

## License

[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) —— 可自由共享、演绎（含商业用途），须署名并相同方式共享。

版权所有 (c) 2026 吴超庆(吴律)。`LICENSE` 文件为 CC BY-SA 4.0 官方英文全文（法律文本以官方发布为准：<https://creativecommons.org/licenses/by-sa/4.0/legalcode>）。

> **第三方内容说明**：`fixtures/`、`scripts/demo.py` 与 `scripts/build_candidates.py` 的预置数据、`assets/data/test-prompts.json` 的样例标题、`assets/showcase/` 截图，以及 `README.md`、`SKILL.md` 与 `references/` 文档示例中出现的文章标题、链接、摘要，来自法院及法律类公众号等公开网络内容（`assets/data/scoring-training.sample.jsonl` 为合成示例、非公开文章），**权利归原作者与原发布机构**；此处仅以元数据与短摘要形式引用并保留来源链接，不含文章全文，**不随本仓库的 CC BY-SA 4.0 许可再授权**。若权利人不同意收录，请提 Issue，我们会删除对应条目。
