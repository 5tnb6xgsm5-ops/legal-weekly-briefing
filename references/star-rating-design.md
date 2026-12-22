# 周报加星评价（Star Rating）设计 v1

> 2026-12-16 · 状态：已实施。实施参数（已定）见 §7：anchor_alpha=1.0 / max_star_rate=0.5 / 10 条 3 期 / score_ceiling=10.0。
> 基础：方案 B（页内勾选 + 导出清单）。替代早期 `toggleFav` 纯视觉切换。下文 §1–§6 为功能设计与使用说明，§7–§8 为实现参数与要点。

---

## 0. 定位（第一性原理）

加星不是书签，是**用户对当期同批条目的二次筛选**——"这期 12 条里，我认为这条更值得看"。
它是相对偏好信号，不是绝对打分。信号进入三层：

| 层 | 用途 | 是否立即生效 |
|---|---|---|
| ① 训练集标签 | 该条 score 上调（保留 base_score 可回滚）→ 影响未来同特征文章的 k-NN 评分 | 入账即写 |
| ② 批次统计 | 每期 k/N、加星率、有效与否 | 入账即写 |
| ③ 长期校准 | 积累足够样本后分析星标特征，校准上调参数 | 样本达标后 |

**不改变**：已发布周报的 MD/HTML 分数与排序、IMA 入库、未加星条目分数。

---

## 1. 功能范围

| 项 | 范围 |
|---|---|
| 可加星对象 | 当周**精选区 12 条**（AI 5 + 纯法律 7，N=12 固定，G8 门禁要求 12 条）；雷达区不开放（非同一条评分赛道，模板现无星按钮） |
| 语义 | 同批相对优选；非绝对质量分、非收藏书签 |
| 交互 | 页内点星（本地暂存）→ 底部「复制加星清单 JSON」→ 粘入 inbox 文件或直接发对话 → `star_ingest.py` 入账 |
| 记录 | star/unstar 事件流 + 每期有效星状态 + 每期批次统计 |
| 生效 | 训练集 score 即时更新；下期 pipeline 起影响 k-NN；当期不动 |
| 回滚 | unstar → 恢复 base_score，重算该期 boundary |

---

## 2. 交互与回流入账（方案 B 落地）

- 星按钮只给精选区卡片，补 `data-url-key / data-date / data-score / data-category / data-title`；
- 点击切换 `.active`，同时写 `localStorage`（key `legal-weekly-stars:<date>`，仅作当次缓冲，不依赖它持久化）；
- 页面底部固定工具条：`已选 N 条 ｜ 复制加星清单 ｜ 下载 JSON`；
- 导出 JSON 结构：

```json
{
  "date": "<期号 YYYY-MM-DD>",
  "stars": [
    {"url": "http://mp.weixin.qq.com/s?...", "title": "...", "score_at_issue": 8.1, "category": "legal"}
  ]
}
```

- 两种回流方式（同一份 JSON）：**A** 存为 `assets/data/stars/inbox/star_<date>.json` 后跑 `star_ingest.py`；**B** 直接粘贴到对话由 Agent 写入同一 inbox。
- `star_ingest.py` 入账成功后把 inbox 文件移入 `inbox/archive/`。

---

## 3. 评分规则

### 3.1 即时规则（确定性，v1 主规则）：同批第 k 名锚定

变量：`k` = 该期加星条数，`N` = 12（精选区条数）。

| 步骤 | 规则 |
|---|---|
| 有效性 | `1 ≤ k ≤ 6`（`k/N ≤ 0.5`）有效；`k=0` 无信号；`k≥7` 信号失效，valid=false、不调分、提示"加星过密" |
| 锚点 | `boundary = 该期精选区原始分数降序第 k 位`（scores_desc[k-1]） |
| 上调 | 每条加星文章：`final = min(10.0, max(base_score, boundary))`，其余字段不变 |
| 只升不降 | 未加星条目不动；已高于 boundary 的保持原分 |
| 回写 | 训练集该行：`base_score=原 score`、`score=final`、`star=true`、`star_date`、`star_bonus=final−base`、`star_batch_k=k` |

**为什么不用固定 +0.4**：固定常数表达不了"同批相对"；用第 k 名锚定，稀缺度自动编码进结果——k=1 单星移到本批第 1 名，k=6 只到第 6 名，全员星（k=12）无信号自然失效。

**示例（合成，非真实期次）**（假设精选 12 条降序：9.4, 9.4, 9.1, 9.1, 9.1, 9.0, 9.0, 8.8, 8.6, 8.4, 8.1, 8.0）：

| 该期 k | boundary | 加星条（原分 8.1）调整后 | 说明 |
|---|---|---|---|
| 1 | 9.4 | 8.1 → **9.4**（+1.3） | 唯一一星 = 本批前列 |
| 2 | 9.4 | 8.1 → 9.4 | |
| 3 | 9.1 | 8.1 → 9.1 | |
| 6 | 9.0 | 8.1 → 9.0 | |
| ≥7 | — | 不变 | 信号失效告警 |

可调参数：`anchor_alpha`（默认 1.0 全对齐；保守取 0.5 → 8.1→8.75）、`score_ceiling`（默认 10.0）。

### 3.2 样本积累后的校准（第二阶段）

- **触发**：累计有效星标 ≥ 10 条 且 覆盖 ≥ 3 期（`min_star_samples` / `min_issues`）。
- **分析脚本** `star_analyze.py` 输出报告（`assets/data/stars/reports/star_analysis_<date>.md`）：
  1. 批次统计：每期 k、k/N、加星率趋势；
  2. 同批对照：⭐组 vs 非⭐组的原分均值差、原分排名分位（星星在原批平均排第几）；
  3. 特征偏差：⭐条目的 7 维（legal）/4 维（ai-legal）分布 vs 非⭐，找出被系统性低估/高估的维度；
  4. 来源/领域分布、单星批次单独列示；
  5. 稳健性：剔除单星样本后结论是否仍成立。
- **校准动作（经人工确认后才改）**：调 `anchor_alpha` / `score_ceiling`；或改特征权重；或 k-NN 邻居加权（星标样本权重 ×1.2）。校准后**从 base_score 全量重算**，不叠加，跑 verify 回归。

### 3.3 明确不做

- 不改已发布期周报的分数与排序；
- 不给未加星条目降分；
- 不自动修改特征权重/评分公式（需人工确认）；
- 不把星标当 IMA 入库或下期精选的硬门槛。

---

## 4. 数据结构调整

### 4.1 新增目录 `assets/data/stars/`

| 文件 | 内容 | 写入 |
|---|---|---|
| `star_events.jsonl` | 事件流（append-only）：`{event_id, date, url, url_key, title, category, score_at_issue, action: star\|unstar, ts, source: html\|chat}`；`event_id = sha1(date\|url_key\|action)[:12]` 幂等 | ingest |
| `star_state.json` | 每期当前有效星：`{date, n, k, starred:[{url_key,title,score_at_issue}], updated_at}`（由事件重放） | ingest |
| `batch_stats.jsonl` | 每期一行：`{date, n, k, star_rate, valid, invalid_reason, boundary, scores_desc, bonus_map:{url_key: bonus}}` | ingest |
| `inbox/star_<date>.json` | 页面导出原文件；处理后移 `inbox/archive/` | 用户/Agent |
| `reports/star_analysis_<date>.md` | 样本达标后的分析报告 | analyze |

### 4.2 训练集 `assets/data/scoring-training.jsonl` 行扩展

新增可选字段（旧行不动，缺省视为未星）：`url_key`、`star: true`、`star_date`、`base_score`、`star_bonus`、`star_batch_k`。
`score` 为调整后分数；`scoring_note` 追加 `+用户加星(<期号>, k=<k>, <base>→<final>)`（示例）。

> 现状缺口：训练集无 `url_key` / `url` 字段 → **从本期起注入时写入 `url_key`**；存量条目按 title 从 `candidates_merged.jsonl` 回填一次。匹配优先级：`url_key` → `title+category`。

### 4.3 `assets/config/settings.yaml` 新增

```yaml
star:
  enabled: true
  scope: featured          # 只对精选区
  max_star_rate: 0.50      # k/N 超过视为信号失效
  anchor_alpha: 1.0        # boundary 对齐系数
  score_ceiling: 10.0
  min_star_samples: 10
  min_issues: 3
```

---

## 5. 统计分析流程

```
周报 HTML（星按钮）
   ↓ 点星 → 复制/下载 JSON
inbox/star_<date>.json
   ↓ star_ingest.py
① 校验：date 有对应 周报_<date>.md；url_key 在当期精选 12 条内（不在 → reject 并提示）
② 写 star_events（event_id 去重，幂等）
③ 重算该期 star_state + batch_stats（k、star_rate、valid、boundary、bonus_map）
④ 更新训练集：匹配 url_key/title → base_score / score / star 等字段；unstar → 回滚 base_score
⑤ 同批 k 变化时重算同批其他星条目（boundary 可能移动）
⑥ 累计样本 ≥ 阈值 → 提示可跑 star_analyze.py
   ↓ star_analyze.py（手动或达标后）
统计分析报告 → 人工审阅确认 → 调 settings 参数 → 从 base_score 全量重算 → verify 回归
```

---

## 6. 边界处理

| 场景 | 处理 |
|---|---|
| k=0（无加星） | 无信号；batch_stats 记 k=0、valid=false；不调分不告警 |
| 只有 1 条加星 | 有效；k=1 → boundary=当期最高分 → 视为本批前列（示例 8.1→9.4） |
| k/N > 0.5（≥7） | 信号失效：不调分，valid=false，提示"加星过密"；保留事件备查 |
| 重复加星（同 URL 同期多次） | 幂等：event_id 去重；状态取最新事件；导出只含 active 集 |
| 跨期重复文章 | 同一 `url_key` 在不同期各自独立入账（各期各有精选与 boundary）；训练集按 `url_key` 定位同一行，从 `base_score` 重算、不叠加 |
| 取消加星 unstar | 追加事件；回滚 base_score；重算该期 boundary（k 减 1） |
| 重跑 ingest | event_id 幂等；分数从 base_score 重算，不叠加 |
| 同批重注入训练集 | 合并规则：已 star 行保留 star 字段与调整后 score，不被原始预测分覆盖 |
| 评分上限 | `final = min(score_ceiling=10.0, boundary)`；boundary 不高于当期已有最高分 |
| 样本不足 | 只记录 + 即时规则；不跑分析/不改参数；报告标注 n/10 |
| 训练集查无此条 | 只记事件、stats 标 orphan，不调分，提示人工检查 |
| 雷达区 / 非精选 URL | 拒绝（v1 scope），列出原因 |
| 已发布周报 | 不回改分数/排序 |

---

## 7. 实施参数与清单（已定）

### 参数取值

| 参数 | 取值 | 说明 |
|---|---|---|
| `anchor_alpha` | 1.0 | boundary 全对齐（示例：8.1→9.4；取 0.5 则为半对齐 8.1→8.75） |
| `max_star_rate` | 0.5 | k/N 超过 0.5（N=12 时即 k≥7）信号失效 |
| `min_star_samples` / `min_issues` | 10 条 / 3 期 | 累计有效星标 ≥10 条且覆盖 ≥3 期，才触发第二阶段分析 |
| `score_ceiling` | 10.0 | 上调封顶 |

### 实施清单

| 文件 | 改动 |
|---|---|
| `scripts/render_html.py` | 星按钮补 data-*；底部导出条；JS：toggleFav + localStorage + 复制/下载 JSON（`toggleFav` / `copyStarList` / `downloadStarList`） |
| `scripts/star_ingest.py`（新） | inbox → events/state/batch_stats → 训练集；幂等、回滚、校验 |
| `scripts/star_analyze.py`（新） | 达标样本分析 + 报告 |
| `scripts/verify.py` | G3 从「模板含 fav-btn」升级为「加星导出闭环」（模板含 fav-btn + data-url-key + copyStarList + starCount） |
| `assets/config/settings.yaml` | 增 `star:` 段 |
| `assets/data/scoring-training.jsonl` | 注入脚本写 `url_key`；存量条目按 title 回填 `url_key` |

---

## 8. 实现要点

- **页面**：`render_html.py` 星按钮 data-*（url_key/url/title/score/category/date）+ 底部导出条（复制加星清单 / 下载 JSON）+ localStorage 缓冲；MD 模板不变，历史其他期 HTML 不回改，新模板对后续期生效。
- **入账**：`scripts/star_ingest.py`（inbox → 事件流 / 每期状态 / 批次统计 / 训练集上调；幂等、回滚、校验、入账归档）；`scripts/star_analyze.py`（样本达标后输出分析报告，样本不足时只提示）。
- **门禁**：`verify.py` G3 为「加星导出闭环」（模板含 fav-btn + data-url-key + copyStarList + starCount，并与 settings.star 开关配合隐藏界面）。公开默认 23 项；维护者开启评分回归时 29 项（实施时点数字）。
- **入账示例（合成）**：以 12 条精选、1 枚加星为例，boundary=9.4，训练集该行 8.1→9.4（base_score=8.1，star_bonus=1.3），生成事件流 / 状态 / 批次统计并归档 inbox。真实运行数据只写本地 `assets/data/stars/`（`.gitignore` 已忽略，不入库）。
- **边界**：空白导出清单默认拒绝（防误触清空某期星标），确需清空加 `--allow-empty`。
- **未包含**：特征权重再校准、k-NN 邻居加权（待样本达标后人工确认）；雷达区加星。
