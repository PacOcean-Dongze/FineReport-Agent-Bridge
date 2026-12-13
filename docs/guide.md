# 2.0 报表制作与验收手册

[安装入口](../README.md) · [模板查询示例](../examples/dashboard.json) · [服务器数据集示例](../examples/server-dashboard.json) · [验收示例](../examples/verify.json)

## 一次完成门店看板

已有 FineReport 11 本地工程和只读 MySQL 连接时，可把下面这段话发给客户端。

> 请调用 finereport_bridge，先核对本机的连接和图表类型。读取安装目录 examples 下的 dashboard.json，用我的销售连接替换 SalesMySQL，先检查视图和最近有数据的月份。生成可搜索、复选门店和区域并可选首尾日期的 CPT。显示净销售额、订单量、客单价、每日趋势、各店销售额和门店明细。保存后检查模板，按数据库独立查询的结果核对全店和两家门店。

示例依赖 [DBeaver Agent Bridge 的模拟数据](https://github.com/PacOcean-Dongze/DBeaver-Agent-Bridge/tree/main/examples/biz_report)。使用其中的 v_daily_store_sales 视图，每行代表一家门店在有订单的一天。count(order_date) 在该粒度下才代表有单天数。没有现成数据时可先用首页的两行测试。

### 两种数据来源

| 选择 | 关键参数 | 注意事项 |
|---|---|---|
| 模板内查询 | connection、sql | 静态 SELECT，输出字段明确且唯一。筛选字段必须出现在输出中 |
| 服务器数据集 | server_dataset | 直接使用设计器中的名称。参数名和字段必须与已部署的定义一致。下拉选项 SQL 仍需本机 JDBC 名称 |

服务器示例中的 StoreSales 代表已有数据集。它需要接受 store_code、region_name、date_begin、date_end 四个参数，输出 order_date、store_name、region_name、order_cnt、net_sales。服务器定义不会被新建或改写。只有明确要求带引号编码列表的旧 MySQL 数据集才使用 quoted。其他情况改回 plain，并核对预览。

### 参数说明

| 对象 | 写法 |
|---|---|
| columns | 1 至 24 列。第一列使用 group 分组或 detail 明细。后续数值用 sum、avg、count，或用 ratio 引用本行较早的两列 |
| metrics | 最多 4 项，且不多于表格列数。ratio 的 numerator 和 denominator 是同一数组中前面项目的编号，从 1 开始，分母为 0 时显示 0 |
| format | money 保留两位，integer 显示整数，number 最多两位小数，percent 显示百分比 |
| charts | 0 至 6 张纵向排列的单指标原生图。kind 为 line、bar、column、pie。每张填 title、category、value，可选 label 和 height。分类值按求和展示 |
| filters | 最多 12 个控件，name 用字母和下划线开头，label 是显示文字。date 用 from、through 或 eq，text 可用 contains，combo 和 multi 使用选项字典 |
| 选项字典 | options_sql 输出 opt_key 和 opt_label，或指定已有的 options_dataset。键值不含逗号。未选时不传引号前后缀 |
| 模板查询筛选 | 填 field，工具按查询输出列生成外层条件。先筛选再汇总时请使用明细 SQL。注意 TOP、LIMIT、分组和排序在嵌套查询中的语义。日期按天计算 |
| 服务器筛选 | 不填 field，按服务器既有参数绑定。不会修改 FineDB。多选的实际值、引号和日期格式取决于服务器约定 |

在过滤查询里使用只读账号。生成的筛选条件通过帆软公式处理参数，并非数据库预编译绑定。不要依赖静态检查控制权限，不要将本地报表直接发布到公网。面向复杂生产环境请使用管理员审核的服务器数据集并在目标环境验证。

## 修改已有报表

先用 fr_inspect_template 查看数据集及参数。只有明确需要核对查询且模板可信时才开启 include_sql，它会把 SQL 返回给当前客户端。来源不明的模板不要预览。

1. 用 fr_clone_template 另存可信模板，或直接使用修改工具生成新版本。
2. 用 fr_create_dataset 追加本地 JDBC 数据集，或用 fr_bind_server_dataset 把指定来源的字段和图表改绑到同字段的服务器数据集。原本地定义会保留，控件字典和自定义公式请单独检查。
3. 用 fr_upsert_param 在 CPT 新增筛选。模板查询会同步控件、模板默认值、数据集参数。以后更新相同类型的默认值时省略 field，避免重复条件。服务器参数由设计器管理。
4. 用 fr_create_chart 在工作表末尾追加图表。用 fr_patch_js_event 生成控件 clear、copy、enable、disable 动作。事件限 afteredit、stopedit、click，默认拒绝替换已有事件。自定义脚本请在设计器维护。
5. 每次都将返回的 viewlet 作为下一步输入。重新打开最终文件，避免在设计器里保存旧标签。

## 本机后台验收

安装器发现 Microsoft Edge 时会尝试安装 Playwright。缺依赖时运行 preview-setup.cmd，可复用 Edge，无 Edge 时尝试下载 Chromium。先启动本机帆软预览服务。服务需要登录时双击 preview-login.cmd，在专用窗口完成登录后回到命令行按回车。会话 Cookie 按 Windows 用户加密，仅供相同预览来源使用。不会读取现有浏览器个人资料。需要清除副本时运行 preview-forget.cmd，仍需在平台单独注销账号。

- fr_diagnose_errors 使用未登录 HTTP 请求定位问题。即使已有加密会话，这一步也可能报告 LOGIN_OR_PERMISSION。浏览器工具会使用保存的会话。
- fr_preview_screenshot 在隔离的无头浏览器访问本机分页预览，等待单元格并保存 PNG。图片位于用户运行目录 screenshots 内，可能包含敏感数据。仅捕获首个分页，过长时标记 height_limited。FRM、大屏、仅画布或自定义渲染可能无法识别。
- fr_compare_data 对照首个分页内独立计算的 expected，如 A3、C3、E3。数字可带千位分隔符，tolerance 为绝对误差，缺失值不会当作 0。由数据库工具提供期望值。先确定显示精度和口径。
- fr_test_filters 每次接受 1 至 4 组 URL 传参及预期值。多选传实际键，普通字典传 S001,S003，旧版带引号字典传 'S001','S003'。它核对每组结果，控件点击体验需另行检查。不要用从同一报表读出的值作为独立基准。
- 核对新建报告的 kpi_cells 和 viewlet，再编辑 verify.json。示例数值只适用于匹配的演示数据。报告没有数据时还要检查是否超出原始日期范围、未选控件是否多传了引号、JDBC 名称是否准确以及数据权限。
- 浏览器工具仅面向受信任的本机工程。可见的文本和检查结果会返回调用它的智能体，截图默认仅保存在本机。关闭外部网络资源可能影响第三方组件。
