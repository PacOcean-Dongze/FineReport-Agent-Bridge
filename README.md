# FineReport Agent Bridge

用本地 MCP 让智能体在 FineReport 11 工程里生成可编辑的 CPT 报表。你可以让它写 SQL、做明细表、生成柱形图、条形图、折线图或饼图，也可以修改已有 CPT / FRM 的静态文字或一个命名数据集并另存副本。

**[下载 Windows ZIP](https://github.com/PacOcean-Dongze/FineReport-Agent-Bridge/archive/refs/heads/main.zip)** · [Skill](skills/finereport-agent/SKILL.md) · [MCP JSON](mcp.example.json) · [工程配置示例](config.example.json) · [首次试跑参数](examples/create.json)

## 只选你正在使用的客户端

下载后右键选择“全部解压”。每份指南都能独立完成安装。请保留整个目录，双击下面对应的一个文件即可。根目录的 `setup.cmd` 是同一套安装程序的选择菜单，无需重复运行。

| 客户端 | 解压后双击 | 自动完成的内容 |
|---|---|---|
| [WorkBuddy 教程](agents/WorkBuddy/README.md) | `agents\WorkBuddy\setup.cmd` | 合并 mcp.json，安装 Skill |
| [Codex 教程](agents/Codex/README.md) | `agents\Codex\setup.cmd` | 合并 config.toml，安装 Skill |
| [Gemini CLI 教程](agents/Gemini-CLI/README.md) | `agents\Gemini-CLI\setup.cmd` | 合并 settings.json，安装 Skill |
| [DeepSeek 教程](agents/DeepSeek/README.md) | `agents\DeepSeek\setup.cmd` | 生成供本地模型客户端导入的 JSON 和 Skill |
| [其他 MCP 客户端](agents/Generic/README.md) | `agents\Generic\setup.cmd` | 生成标准 stdio 配置和 Skill |

## 首次使用

1. 准备 Windows x64、本地 FineReport 11 设计器及可写工程。在设计器中打开「服务器 → 定义数据连接」，新建或选用只读 JDBC 连接，测试成功后记下**连接名称**。安装器尝试通过 WinGet 补装 Python 3.13 x64，自动创建虚拟环境并下载依赖。FineReport、数据库和 JDBC 驱动由你准备。
2. 运行选中客户端的脚本。核对工程目录、预览地址、连接名称和数据库类型。无需向智能体提供密码。客户端共用一个工程配置。
3. 重启客户端，发出下面的测试指令。把 SalesMySQL 换成真实的 MySQL 连接名。

> 请调用 finereport_bridge 的 fr_status，再用 SalesMySQL 连接生成“区域销售演示”。用 SELECT 'East' AS area, 120 AS revenue UNION ALL SELECT 'West', 80 作为数据集，按 area 画 revenue 柱形图，下面附中文明细表。请先检查 SQL，保存后检查模板并返回预览链接。如果没有柱形图示例就生成纯表。

刷新设计器目录，打开 `AgentReports/区域销售演示.cpt` 并预览。应看到 East 120 和 West 80。SQL Server 也可使用这条查询。Oracle 请改用 `SELECT 'East' AS "area", 120 AS "revenue" FROM dual UNION ALL SELECT 'West', 80 FROM dual`。

## 连接数据库与制作实际报表

| 设计器连接名示例 | 向导选项 | JSON 方言 |
|---|---|---|
| SalesMySQL | 1 MySQL | mysql |
| SalesMSSQL | 2 SQL Server | sqlserver |
| SalesOracle | 3 Oracle | oracle |
| SalesPG | 4 PostgreSQL | postgres |
| LocalDemo | 5 SQLite | sqlite |

连接名必须和当前工程完全一致。桥接器将查询和连接名写进模板，FineReport 在预览时使用自己的 JDBC 驱动与权限执行查询。工具只检查单条 SELECT 的语法和字段映射，无法验证表是否存在或限制所有数据库函数的行为。请使用只读账号，控制返回行数，预览前核对 SQL。只处理可信工程及模板，智能体可能将工具返回的路径、字段和标签发送给模型服务商。

使用 [DBeaver Agent Bridge](https://github.com/PacOcean-Dongze/DBeaver-Agent-Bridge) 的演示数据时，先导入包含 `v_daily_store_sales` 的数据库，再在 FineReport 中为它配置连接。把 [区域汇总](examples/region.sql) 或 [月度趋势](examples/trend.sql) 内容发给智能体，指定连接名、分类列和金额列 turnover。也可以另行授权数据库 MCP 核实字段。

## 工具和范围

| 工具 | 用途 |
|---|---|
| fr_status | 查看登记的连接、驱动文件提示和本机图表示例 |
| fr_list / fr_inspect | 搜索模板，读取工作表、字段、标签和图表数量 |
| fr_check_sql | 按登记方言解析查询，不执行 |
| fr_create | 生成 1 至 24 列的表格，可附一张单指标图 |
| fr_revise | 替换精确文字或一个命名 JDBC 查询，另存新版本，复杂公式和图表引用需人工复核 |
| fr_preview | 生成本机链接，检查 HTTP 状态，可选择打开浏览器 |

本项目直接写本地 XML 模板，同名自动加 _v2 等后缀。没有远程发布、自动登录或任意设计器界面操作功能。预览需要本地服务运行及相应权限，HTTP 成功也要核对画面和数据。加密模板和超过 16 MB 的模板不支持读取。

## 排障与维护

- 双击 `check.cmd` 查看 MCP 握手、7 个工具和当前工程。修改连接、端口或工程请用 `configure.cmd`，更换工程后要重新登记连接。
- 出现找不到路径时，确认已完整解压，检查安装窗口所示阶段。若 WinGet 不可用，安装 Python 3.13 x64 后再运行。运行环境位于 `%USERPROFILE%\.finereport-agent-bridge`，避开 Microsoft Store Python 可能重定向的 LocalAppData。
- 图表依赖工程自带的中文示例目录 `reportlets/doc/Chart`。若 fr_status 缺少所需类型，请恢复对应版本的官方示例或选 table。仓库不分发帆软模板。
- 预览跳转登录时请在本机浏览器登录，或从设计器直接预览。若连接报错，请检查当前工程、驱动和连接名。
- 更新时解压新版并重跑对应脚本。配置变更前会备份已有文件，遇同名条目冲突会停止自动合并。卸载时关闭客户端，移除对应的 finereport_bridge 条目和 finereport-agent Skill。所有客户端停用后可移除运行目录，已生成的报表仍留在工程中。
