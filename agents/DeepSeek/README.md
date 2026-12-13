# DeepSeek 接入 FineReport

## 1 · 准备

在 Windows x64 上准备好 DeepSeek 和本地 FineReport 11。在设计器「服务器 → 定义数据连接」中测试一个只读连接，记下名称。选择支持本地 stdio MCP 和工具调用的桌面客户端，配置好 DeepSeek 模型后，在该客户端添加 MCP 服务。仅在浏览器中打开模型聊天页无法启动本机进程。

## 2 · 安装

[下载完整 ZIP](https://github.com/PacOcean-Dongze/FineReport-Agent-Bridge/archive/refs/heads/main.zip)，右键全部解压。双击 `agents\DeepSeek\setup.cmd`。首次使用需要联网下载 Python 依赖，若自动安装 Python 失败，请安装 Python 3.13 x64 后重试。

首次配置按顺序填写，方括号内正确时按回车即可。

1. 工程路径填安装目录或实际的 `webapps\webroot\WEB-INF\reportlets` 文件夹。
2. 预览地址默认 `http://127.0.0.1:8075/webroot/decision/view/report`，端口按实际修改，不含问号。
3. 输入设计器中的连接名，回车后选 1 MySQL、2 SQL Server、3 Oracle、4 PostgreSQL 或 5 SQLite。可再添加连接，最后在连接名称留空时按回车结束。不要输入密码。

以后重跑会沿用配置，修改时双击根目录 `configure.cmd`。

## 3 · 启用

安装完成后继续以下操作。

1. 选择导入 JSON，使用下方的本机文件。如果客户端只允许手填，名称填 finereport_bridge，类型选 stdio，命令复制 command 的值，参数按顺序逐项填写 args 中的三个值。
2. 保存并启用服务，在当前对话中开启 MCP 工具调用。确认当前选中的 DeepSeek 模型能调用工具。
3. 如果客户端支持 Skill，导入 `%USERPROFILE%\.finereport-agent-bridge\skills\finereport-agent`。否则可把 [SKILL.md](../../skills/finereport-agent/SKILL.md) 正文放入助手指令。

本机 JSON 位于 `%USERPROFILE%\.finereport-agent-bridge\mcp.json`，可在资源管理器地址栏输入该路径。仓库的 [示例](../../mcp.example.json) 含占位符，请优先使用安装后生成的文件。手动合并时只添加 finereport_bridge，保留其他服务。

## 4 · 验收

> 请实际调用 finereport_bridge 的 fr_status，列出可用连接和图表。使用我指定的连接执行制表流程，用 SELECT 1 AS demo_value 做一张名为“连接测试”的纯表，列标题为测试值。检查生成的 CPT 并返回预览链接。

Oracle 改用 `SELECT 1 AS "demo_value" FROM dual`。在设计器刷新 AgentReports 打开新模板，预览应显示 1。若出现登录页，请在本机登录。若工具列表为空，先双击根目录 `check.cmd`，确认出现 fr_status 等 29 个工具，再检查客户端是否启用服务并重启。

## 5 · 可选的后台验收

检查 fr_status 返回的 version 是否为 2.0.0。没有浏览器依赖时双击根目录 preview-setup.cmd。若本地帆软要求登录，双击 preview-login.cmd，在独立窗口完成登录后回到命令行按回车。运行 preview-forget.cmd 可清除本机保存的会话。无需在聊天中提供密码。

让智能体调用 fr_preview_screenshot 预览“连接测试”的实际文件，并用 fr_compare_data 检查 A3 的值是否为 1。制作筛选看板可参考 [参数、图表和取数验收手册](../../docs/guide.md)。

[返回首页，查看图表范例和排障步骤](../../README.md)
