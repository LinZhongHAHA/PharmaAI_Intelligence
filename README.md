# PharmaAI Intelligence

医药 AI 行业情报日报智能体（Databricks Genie 定时任务）的代码与配置。每天 07:00（Asia/Shanghai）运行：联网采集医药 AI 新闻，做事实核查、评分和筛选，然后生成简体中文日报。

## 仓库内容

| 路径 | 说明 |
|---|---|
| `prompts/daily_task_prompt.md` | 定时任务的完整工作流提示词，包含三层采集、八维度分析、评分、门槛、报告结构、来源链接与来源优先级要求 |
| `Config/ranking_rules.json` | 评分权重、入选门槛、时间窗口、来源优先级 Tier 定义 |
| `Config/search_queries.json` | 中英文检索词 |
| `Config/source_registry.json` | 信息源登记，记录采集方式（未验证任何 RSS/API） |
| `src/scoring_and_save.py` | 评分、门槛筛选、Tier 优先排序、History 去重与追加、报告/数据/日志保存、链接自检 |

本仓库**不包含**运行产出：Reports、Structured_Data、History、Logs。这些文件只保存在 Databricks Workspace：
`/Workspace/Users/lin.zhong@pfizer.com/AI news/PharmaAI_Intelligence/`

## 评分与门槛

- 权重：医药相关性 25%、证据质量 25%、业务影响 20%、监管重要性 15%、创新 10%、跨职能 5%
- 入选门槛：总分≥75，且为 Verified，相关性≥70，证据质量≥70；每天最多 5 条
- 时间窗口：优先取过去 24 小时，最多扩到 72 小时
- 来源优先级：Tier 1 中国国家政府官方政策 > Tier 2 FDA 等国际权威官方机构 > Tier 3 重点药企官方公告与同行评审研究 > Tier 4 行业媒体。优先级只影响排序和取舍，不放宽门槛。

## 使用示例

```python
import sys; sys.path.append("src")
from scoring_and_save import score_and_select, check_links, save_outputs, append_history

events = score_and_select(events)        # events 由智能体经核实后构建
missing = check_links(report_md, events) # 应为空列表
paths = save_outputs(report_md, events, "2026-12-30", log={"run_date": "2026-12-30"})
append_history(events, "2026-12-30", "run1")
```

可通过环境变量 `PHARMAAI_BASE_DIR` 修改输出目录。
