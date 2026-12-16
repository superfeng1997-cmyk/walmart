# walmart
walmart工作

## Harbor · 美国站 WFS 运营工作台

[本地启动与使用说明](workbench/README.md) · [连接 Walmart 与 AI 模型](workbench/docs/connections.md) · [产品方案](workbench/docs/plan.md) · [报表指南](workbench/docs/data.md)

**1.6 · AI 广告分析**　在「广告表现」导入一份报表，再进入「AI 广告分析」。按自定 ACOS 和点击门槛筛选需要复核的投放，按需调用 Ollama、OpenAI 或 DeepSeek 解读。支持单独分析商品、广告活动、关键词和搜索词。[查看分析页](workbench/docs/ad-analysis.png) · [核对指标与示例](workbench/docs/data.md#ai-广告分析)

一个本机管理员账号可以切换多家店铺，分别管理商品、成本、库存和简报。升级时请先[备份原数据库](workbench/README.md#数据保存与恢复)，继续用原管理员账号登录。

[9 份 CSV 模板](workbench/templates)均含一行填写示例。在「数据中心」可以逐份下载或一次打包。支持按店铺自定义运营简报，在「API 与 AI」单独设置 Walmart Connect 广告 API。[美国站下载清单](workbench/docs/reports.csv) · [报表导入与核对](workbench/docs/reports.md)

下载并解压后，进入 `workbench` 目录。可先用浏览器打开 `demo.html` 查看模拟数据。

要连接真实店铺，请启动本地版并以管理员登录，点击顶部「API 与 AI」。可按店铺分别测试 Walmart Marketplace 和 Walmart Connect，选择本机 Ollama、OpenAI 或 DeepSeek。广告 API 当前仅支持只读测试，绩效数据仍从文件导入。离线演示仅展示设置流程。

![模拟数据概览](workbench/docs/overview.png)
