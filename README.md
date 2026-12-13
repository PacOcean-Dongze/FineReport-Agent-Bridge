# FineReport Agent Bridge 2.0

让 Codex、WorkBuddy 等本地智能体生成可编辑的 FineReport 11 报表。在一个 CPT 里组合日期范围、可搜索复选框、指标、趋势、门店对比和明细，用后台浏览器核对报表与数据库数值。

**[下载 Windows ZIP](https://github.com/PacOcean-Dongze/FineReport-Agent-Bridge/archive/refs/heads/main.zip)** · [看板制作与验收](docs/guide.md) · [Skill](skills/finereport-agent/SKILL.md) · [MCP JSON](mcp.example.json) · [工程配置示例](config.example.json)

## 2.0 主要变化

- 原有 13 个工具继续可用，新增 16 个工具和 3 个只读资源。
- 支持发现本地 FineDB 中的连接和服务器数据集，搭建带参数的报表，生成或改绑原生图表。服务器数据集需预先存在。
- 支持结构检查、预置控件事件、后台截图和单元格数据核对。浏览器依赖和登录会话独立于基本制表功能。
- 升级时完整解压新版，再运行所用客户端的 setup.cmd。运行环境现在包含 frstudio 目录，不能只替换 report.py。安装程序备份变更的文件，保留已有连接。重启客户端后让它调用 fr_status，版本应为 2.0.0。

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

## 直接让智能体切库制表

> 使用 finereport_bridge 查看已登记的连接。用 biz_report 对应的 MySQL 连接切换到 world，检查 SELECT Name, Population FROM city ORDER BY Population DESC LIMIT 10，制作城市人口柱形图。告诉我实际 SQL 和预览链接。

只要帆软的 JDBC 账号能读取同一 MySQL 服务器的 world，就无需运行 configure.cmd。业务库权限由帆软账号决定。DBeaver 成功不代表帆软已获授权。

| 工具 | 示例参数 | 结果 |
|---|---|---|
| list_databases | `{}` | 列出本机登记的 JDBC 名称和方言。需要在线库清单时另用 dbeaver_bridge 的同名工具 |
| switch_database | `{"connection":"biz_report","database":"world"}` | 返回 biz_report/world，保留原 JDBC 名称 |
| current_database | `{}` | 查看本进程的报表目标，重启清空 |
| test_connection | `{"connection":"biz_report","database":"world","table":"city"}` | 生成连接验证 CPT 并检查本机预览地址。需打开预览看到 1，才能确认 JDBC 查询执行成功 |
| add_connection | `{"connection":"Warehouse","dialect":"sqlserver"}` | 登记已在设计器建立的连接，不会创建 JDBC 账号 |
| sync_connections | `{"viewlet":"AgentReports/示例.cpt"}` | 刷新本机列表，发现指定可信模板的 JDBC 引用。另传 register 和 dialect 可登记其中一个名称 |

后续 fr_check_sql、fr_create、fr_revise 的 connection 使用返回的完整目标，例如 `biz_report/world`。也可用 @current，但多对话共享进程时应使用完整目标。MySQL 普通查询会把 FROM city 改为 FROM `world`.city，遇到其他库的表引用会拒绝。先审阅 fr_check_sql 返回的 SQL。切回原连接仅传 connection 为 biz_report。旧报表不会自动改库。选择目标不授予数据库权限。

其他数据库类型请切换已登记的 JDBC 名称。新服务器先到设计器建立并测试连接，再调用 add_connection 或运行 configure.cmd。同步只处理本机登记和模板引用，不从其他应用导入密码。

## 连接数据库与制作实际报表

| 设计器连接名示例 | 向导选项 | JSON 方言 |
|---|---|---|
| SalesMySQL | 1 MySQL | mysql |
| SalesMSSQL | 2 SQL Server | sqlserver |
| SalesOracle | 3 Oracle | oracle |
| SalesPG | 4 PostgreSQL | postgres |
| LocalDemo | 5 SQLite | sqlite |

连接名必须和当前工程完全一致。桥接器将查询和连接名写进模板，FineReport 在预览时使用自己的 JDBC 驱动与权限执行查询。fr_check_sql 只检查单条 SELECT 的语法和字段映射，无法验证表是否存在或限制所有数据库函数的行为。请使用只读账号，控制返回行数，预览前核对 SQL。只处理可信工程及模板，智能体可能将工具返回的路径、字段和标签发送给模型服务商。

使用 [DBeaver Agent Bridge](https://github.com/PacOcean-Dongze/DBeaver-Agent-Bridge) 的演示数据时，先导入包含 `v_daily_store_sales` 的数据库，再在 FineReport 中为它配置连接。把 [区域汇总](examples/region.sql) 或 [月度趋势](examples/trend.sql) 内容发给智能体，指定连接名、分类列和金额列 turnover。也可以另行授权数据库 MCP 核实字段。

## 制作与验收看板

[模板内 SQL 参数示例](examples/dashboard.json) · [绑定服务器数据集](examples/server-dashboard.json) · [筛选验收示例](examples/verify.json) · [完整用法](docs/guide.md)

安装程序会把示例复制到 `%USERPROFILE%\.finereport-agent-bridge\examples`。打开智能体后可以这样发出任务。

> 调用 finereport_bridge 检查工程和服务器数据集。读取 dashboard.json 示例，用我指定的连接创建一个门店看板，支持门店搜索复选、区域复选和起止日期。展示净销售额、订单量、客单价、两张图和门店汇总，使用真实数据核对全店和部分门店的指标。

### 29 个工具

| 场景 | 工具 |
|---|---|
| 基础报表 | fr_status、fr_list、fr_inspect、fr_check_sql、fr_create、fr_revise、fr_preview |
| 连接管理 | list_databases、switch_database、current_database、add_connection、sync_connections、test_connection |
| 发现和试跑 | fr_discover_connections、fr_list_server_datasets、fr_db_dry_run |
| 模板检查与维护 | fr_inspect_template、fr_validate_template、fr_clone_template、fr_patch_js_event |
| 看板制作 | fr_create_dashboard、fr_upsert_param、fr_create_dataset、fr_create_chart、fr_bind_server_dataset |
| 后台验收 | fr_diagnose_errors、fr_preview_screenshot、fr_compare_data、fr_test_filters |

只读 MCP 资源包括 `finereport://local/connections`、`finereport://local/datasets` 和 `finereport://local/templates`。不支持资源的客户端可直接调用对应工具。

- fr_create 适合简单明细和单图。fr_create_dashboard 支持 1 至 24 列、最多 4 个指标、6 张图和 12 个筛选。默认生成到 AgentReports，重名自动递增版本。
- 模板内 SQL 仅接收静态 SELECT，日期、文本、单选、多选通过结构化参数生成。fr_db_dry_run 限随工程安装的 SQLite FRDemo.db。其他数据库可搭配 DBeaver Agent Bridge 做独立查询。服务器数据集不会被改写。
- 发现功能只读本机内置 FineDB 的元数据文件，外置配置库可能没有结果。名称列表可能滞后，请在设计器核实。模板检查按需使用本机 Node.js 做事件语法检查，静态检查不能保证运行一定正确。
- 主要面向 Windows x64 和本地 FineReport 11 工程。CPT 支持新建看板，FRM 以检查、克隆、基础修改为主。没有远程发布或任意脚本执行工具。加密模板及大于 16 MB 的文件不支持读取。

### 后台预览与登录

1. 安装器发现本机 Edge 时会尝试安装浏览器依赖。缺依赖时双击 `preview-setup.cmd`。
2. 启动帆软的本地预览服务。需要登录时运行 `preview-login.cmd`，在独立窗口登录后返回命令行按回车。不要向智能体发送密码。会话仅按当前 Windows 用户加密保存在本机，用 `preview-forget.cmd` 清除本机副本。
3. 让智能体调用 fr_preview_screenshot、fr_compare_data 或 fr_test_filters。对照独立查询的预期值，检查每个单元格的实际结果和匹配状态。仅 HTTP 成功不代表报表数据正确。

## 排障与维护

- 双击 `check.cmd` 查看 MCP 握手、29 个工具、3 个资源和当前工程。修改连接、端口或工程请用 `configure.cmd`，更换工程后要重新登记连接。
- 出现找不到路径时，确认已完整解压，检查安装窗口所示阶段。若 WinGet 不可用，安装 Python 3.13 x64 后再运行。运行环境位于 `%USERPROFILE%\.finereport-agent-bridge`，避开 Microsoft Store Python 可能重定向的 LocalAppData。
- 图表依赖工程自带的中文示例目录 `reportlets/doc/Chart`。若 fr_status 缺少所需类型，请恢复对应版本的官方示例或选 table。仓库不分发帆软模板。
- 后台预览提示登录时，请使用 preview-login.cmd，普通浏览器的会话不与后台共享。若连接报错，请检查当前工程、驱动和连接名。
- 更新时解压新版并重跑对应脚本。配置变更前会备份已有文件，遇同名条目冲突会停止自动合并。卸载时关闭客户端，移除对应的 finereport_bridge 条目和 finereport-agent Skill。所有客户端停用后可移除运行目录，已生成的报表仍留在工程中。

## 测试

在安装后的 Python 环境里执行 `python test_fr.py` 和 `python test_studio.py`。测试使用临时工程和模拟元数据，不要求真实数据库。已在 FineReport 11.5.17 的 MySQL 工程中实测两种看板和日期、门店联合筛选。其他数据库方言需要在目标 JDBC 环境中验收。
