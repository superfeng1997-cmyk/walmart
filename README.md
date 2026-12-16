# walmart
walmart工作

## Harbor · 美国站 WFS 运营工作台

[本地启动与使用说明](workbench/README.md) · [连接 Walmart 与 AI 模型](workbench/docs/connections.md) · [产品方案](workbench/docs/plan.md) · [报表指南](workbench/docs/data.md)

**1.12 · 手机远程看店**　在电脑的「管理 → 手机访问」开启 Tailscale 私有 HTTPS，选定店铺后用手机扫码。手机可看今日销量、父子体逐日销量、利润、库存和广告，AI 问答另行授权。电脑需保持在线。[图解快速上手（PDF）](workbench/docs/phone-guide.pdf) · [首次连接与升级](workbench/docs/phone.md) · [手机概览](workbench/docs/phone-overview.png) · [销量日报](workbench/docs/phone-daily.png)

**1.11 · 桌面后台启动**　首次在新版文件夹运行一次启动脚本，以后双击桌面「Harbor 工作台」只打开浏览器。端口被其他程序占用时自动换用空闲端口。点击右上角头像，选择「退出工作台」并确认即可停止本机服务。[升级与启动说明](workbench/README.md#桌面快捷方式) · [退出入口](workbench/docs/desktop-exit.png)

**1.10 · 使用 ChatGPT 订阅**　在「API 与 AI → AI 模型 → ChatGPT 订阅」安装官方 Codex 组件并登录。账号具有 Codex 权限时，就可以进行广告解读、追问和运营简报问答，无需 OpenAI API Key。按当前账号的 Codex 用量规则使用。[如何登录和停用](workbench/docs/connections.md#chatgpt-订阅) · [查看登录入口](workbench/docs/codex-login.png)

**1.9 · 从桌面启动**　Mac 支持 Apple 芯片和 Intel 处理器。安装 Python 并解压后，Mac 双击 `launch.command`，Windows 双击 `launch.bat`。首次成功运行会在桌面生成「Harbor 工作台」，以后双击图标即可打开。[安装和重建快捷方式](workbench/README.md#桌面快捷方式)

**1.8 · AI 广告分析的本店记忆**　在追问框中输入“请记住新品前 14 天先观察”，或从问答里点「记住这条」「存为记忆」。确认保存后，下次生成解读会自动带入适用的规则。可按店铺管理、限定分析重点、指定仅限本机 Ollama 使用。[查看本店记忆](workbench/docs/ad-memory.png) · [发送范围与隐私](workbench/docs/connections.md#本店记忆) · [查看追问示例](workbench/docs/ad-chat.png)

一个本机管理员账号可以切换多家店铺，分别管理商品、成本、库存和简报。升级时请先[备份原数据库](workbench/README.md#数据保存与恢复)，继续用原管理员账号登录。

[9 份 CSV 模板](workbench/templates)均含一行填写示例。在「数据中心」可以逐份下载或一次打包。支持按店铺自定义运营简报，在「API 与 AI」单独设置 Walmart Connect 广告 API。[美国站下载清单](workbench/docs/reports.csv) · [报表导入与核对](workbench/docs/reports.md)

下载并解压后，进入 `workbench` 目录。用浏览器打开 `demo.html`，在「AI 广告分析」点「体验示例对话」。示例按本机规则回答，不联网或调用模型，刷新后重置。请启动本地版长期保存记忆。

要连接真实店铺，请启动本地版并以管理员登录，点击顶部「API 与 AI」。可按店铺分别测试 Walmart Marketplace 和 Walmart Connect，选择本机 Ollama、ChatGPT 订阅、OpenAI API 或 DeepSeek。广告 API 当前仅支持只读测试，绩效数据仍从文件导入。离线演示仅展示设置流程。

![模拟数据概览](workbench/docs/overview.png)
