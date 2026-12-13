"""Local FineReport 11 template builder. Named JDBC connections only."""

import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from xml.dom import minidom
from xml.etree import ElementTree as ET

import sqlglot
from mcp.server.fastmcp import FastMCP
from sqlglot import exp

from frstudio import VERSION

HOME = Path.home() / ".finereport-agent-bridge"
CONFIG = HOME / "config.json"
app = FastMCP("finereport_bridge")
charts = {
    "column": "ColumnChart/基础柱形图.cpt",
    "bar": "BarChart/基础条形图.cpt",
    "line": "LineChart/折线图.cpt",
    "pie": "PieChart/基础饼图.cpt",
}
dialects = {
    "mysql": "mysql",
    "sqlserver": "tsql",
    "oracle": "oracle",
    "postgres": "postgres",
    "sqlite": "sqlite",
}
sub = ET.SubElement


def settings():
    return json.loads(CONFIG.read_text("utf-8-sig"))


def root():
    p = Path(settings()["reportlets"]).resolve(strict=True)
    if p.name.lower() != "reportlets" or not p.is_dir():
        raise ValueError("Invalid reportlets")
    return p


def inside(rel):
    if Path(rel).is_absolute() or rel.startswith(("/", chr(92))) or ":" in str(rel):
        raise ValueError("Use paths relative to reportlets")
    p = (root() / rel).resolve()
    if (
        not p.is_relative_to(root())
        or p.suffix.lower() not in (".cpt", ".frm")
        or ":" in str(rel)
        or ".." in Path(rel).parts
    ):
        raise ValueError("Use relative reportlet paths")
    return p


def parse(p):
    if p.stat().st_size > 16000000:
        raise ValueError("Template exceeds 16MB")
    xml = p.read_bytes().decode("utf-8-sig")
    if re.search(r"<!DOCTYPE|<!ENTITY", xml, re.IGNORECASE):
        raise ValueError("DTD prohibited")
    return ET.fromstring(xml)


def clean(s):
    if not s.strip() or len(s) > 128 or re.search(r"[\x00-\x1f]|\$\{|\]\]>", s):
        raise ValueError("Invalid caption")
    return s.strip()


def validate(connection, sql):
    kind = settings()["connections"].get(connection)
    if kind not in dialects:
        raise ValueError("Register the FineReport connection via configure.cmd")
    return validate_dialect(kind, sql)


def validate_dialect(kind, sql):
    sql = sql.strip().removesuffix(";").strip()
    if (
        not sql
        or len(sql) > 24000
        or re.search(
            r";|--|/\*|#|@|\$\{|\\|\]\]>|\x00|\b(OUTFILE|DUMPFILE|LOAD_FILE|GET_LOCK|SLEEP|BENCHMARK|PG_SLEEP|NEXTVAL|OPENROWSET|OPENQUERY|LOAD_EXTENSION|WRITEFILE|READFILE)\b",
            sql,
            re.IGNORECASE,
        )
    ):
        raise ValueError("Use one SELECT without comments, macros or variables")
    tree = sqlglot.parse_one(sql, read=dialects[kind])
    if not isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except)) or any(
        isinstance(n, (exp.DDL, exp.DML, exp.Command, exp.Into, exp.Lock)) for n in tree.walk()
    ):
        raise ValueError("SELECT only")
    return sql, tree.named_selects


def link(rel):
    base = settings()["preview"].rstrip("/")
    u = urllib.parse.urlsplit(base)
    if (
        u.scheme not in ("http", "https")
        or u.hostname not in ("localhost", "127.0.0.1", "::1")
        or u.query
        or u.fragment
        or u.username
        or u.password
    ):
        raise ValueError("Only local FineReport endpoints supported")
    return base + "?" + urllib.parse.urlencode({"viewlet": rel})


def save(doc, name, ext=".cpt"):
    if (
        not re.fullmatch(r"[\w -]{1,64}", name)
        or name != name.strip()
        or re.fullmatch(r"CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", name, re.IGNORECASE)
    ):
        raise ValueError("Invalid template name")
    out = root() / "AgentReports"
    if out.is_symlink() or out.is_junction():
        raise ValueError("No output links")
    out.mkdir(exist_ok=True)
    xml = minidom.parseString(ET.tostring(doc, encoding="utf-8"))
    for el in xml.getElementsByTagName("*"):
        for node in list(el.childNodes):
            if node.nodeType == node.TEXT_NODE and node.data.strip():
                el.replaceChild(xml.createCDATASection(node.data.strip("\n\r")), node)
    raw = xml.toxml(encoding="UTF-8")
    ET.fromstring(raw)
    for i in range(1, 10000):
        rel = "AgentReports/" + name + ("" if i == 1 else "_v" + str(i)) + ext
        path = inside(rel)
        if path.parent != out or (root() / rel).is_symlink():
            raise ValueError("Unexpected output path")
        url = link(rel)
        try:
            with path.open("xb") as f:
                f.write(raw)
            return {"viewlet": rel, "file": str(path), "preview": url, "render_verified": False}
        except FileExistsError:
            continue
    raise ValueError("Too many versions")


def native_chart(kind, title, category, value, label):
    if kind not in charts:
        raise ValueError("Invalid chart")
    path = inside("doc/Chart/" + charts[kind])
    if not path.exists():
        raise ValueError(
            "Missing local sample "
            + charts[kind]
            + ". Install FineReport Chinese examples or choose table."
        )
    obj = parse(path).find(".//CellElementList/C/O[@t='CC']")
    if obj is None or any(
        x.tag in ("JavaScript", "JS", "Listener", "Connection", "Query", "HyperLink")
        for x in obj.iter()
    ):
        raise ValueError("Incompatible local sample")
    defs = obj.findall(".//ChartDefinition/*")
    if len(defs) != 1:
        raise ValueError("Expected one chart dataset")
    d = defs[0]
    d.find("TableData/Name").text = "ds1"
    if kind == "pie":
        d.set("seriesName", category)
        d.set("valueName", value)
        d.find("CategoryName").set("value", "")
    else:
        d.find("CategoryName").set("value", category)
        d.find("ChartSummaryColumn").attrib.update(
            name=value, customName=label, function="com.fr.data.util.function.SumFunction"
        )
    caption = obj.find(".//Title4VanChart/Title/O")
    if caption is not None:
        caption.text = title
    for u in obj.iter("UUID"):
        u.set("uuid", str(uuid.uuid4()))
    return obj


def cell(grid, col, row, style, span=1):
    attrs = {"c": str(col), "r": str(row), "s": str(style)}
    if span > 1:
        attrs["cs"] = str(span)
    return sub(grid, "C", attrs)


def styles(book):
    ls = sub(book, "StyleList")
    for fg, bg, size, bold in [
        ("FFFFFF", "16324A", 108, 1),
        ("FFFFFF", "007C79", 78, 1),
        ("193349", "F1F6FA", 76, 0),
    ]:
        st = sub(ls, "Style", horizontal_alignment="0", vertical_alignment="0", imageLayout="1")
        font = sub(st, "FRFont", name="Microsoft YaHei", style=str(bold), size=str(size))
        for target, rgb in [
            (sub(font, "foreground"), fg),
            (sub(sub(st, "Background", name="ColorBackground"), "color"), bg),
        ]:
            sub(target, "FineColor", color=str(int(rgb, 16) - 16777216), hor="-1", ver="-1")
        border = sub(st, "Border")
        for side in ["Top", "Bottom", "Left", "Right"]:
            sub(border, side, style="1")


@app.tool()
def fr_status() -> dict:
    """Registered JDBC aliases, installed driver hints and local chart support."""
    from importlib.util import find_spec

    return {
        "version": VERSION,
        "preview_installed": find_spec("playwright") is not None,
        "session_file_present": (HOME / "preview-session.bin").is_file(),
        "reportlets": str(root()),
        "connections": settings()["connections"],
        "preview": settings()["preview"],
        "charts": [k for k, v in charts.items() if inside("doc/Chart/" + v).is_file()],
        "jdbc_jars": [
            p.name
            for p in (root().parent / "lib").glob("*.jar")
            if re.search(
                "ojdbc|mysql-connector|mssql-jdbc|postgresql|sqlite-jdbc", p.name, re.IGNORECASE
            )
        ],
    }


@app.tool()
def fr_list(keyword: str = "", offset: int = 0) -> dict:
    """Search CPT and FRM files, 100 per page."""
    base = root()
    files = sorted(
        p.relative_to(base).as_posix()
        for p in base.rglob("*")
        if p.suffix.lower() in (".cpt", ".frm")
        and keyword.casefold() in p.as_posix().casefold()
        and not p.is_symlink()
    )
    return {"total": len(files), "files": files[offset : offset + 100]}


@app.tool()
def fr_inspect(viewlet: str) -> dict:
    """List sheets, named datasets, bound columns and static labels."""
    doc = parse(inside(viewlet))
    return {
        "root": doc.tag,
        "sheets": [s.get("name") for s in doc.findall("./Report")],
        "datasets": [
            {
                "name": ds.get("name"),
                "connection": (ds.findtext("Connection/DatabaseName") or "").strip(),
            }
            for ds in doc.findall(".//TableDataMap/TableData")
        ],
        "columns": [i.attrib.get("columnName") for i in doc.findall(".//O[@t='DSColumn']/Attributes")][
            :150
        ],
        "chart_count": len(doc.findall(".//ChartDefinition")),
        "labels": [
            i.text.strip()[:80]
            for i in doc.findall(".//C/O")
            if not i.get("t") and i.text and i.text.strip()
        ][:50],
    }


@app.tool()
def fr_check_sql(connection: str, sql: str) -> dict:
    """Parse a SELECT in the registered dialect. No database execution."""
    jdbc, stmt, fields = prepare(connection, sql)
    return {
        "jdbc": jdbc,
        "sql": stmt,
        "dialect": settings()["connections"][jdbc],
        "output_names": fields,
        "executed": False,
    }


@app.tool()
def fr_create(
    name: str,
    title: str,
    connection: str,
    sql: str,
    columns: dict[str, str],
    chart: str = "table",
    category: str = "",
    value: str = "",
) -> dict:
    """Create versioned native CPT. columns maps explicit SQL aliases to labels. chart: table, column, bar, line or pie. Pre-aggregate one row per category."""
    title = clean(title)
    connection, sql, fields = prepare(connection, sql)
    if not 1 <= len(columns) <= 24 or len({k.casefold() for k in columns}) != len(columns):
        raise ValueError("Provide 1–24 unique columns")
    for field, label in columns.items():
        if not re.fullmatch(r"[^\W\d]\w{0,63}", field) or field.casefold() not in [
            f.casefold() for f in fields
        ]:
            raise ValueError("Specify explicit SQL aliases: " + field)
        clean(label)
    n = len(columns)
    doc = ET.Element("WorkBook", xmlVersion="20211223", releaseVersion="11.5.0")
    ds = sub(
        sub(doc, "TableDataMap"), "TableData", {"name": "ds1", "class": "com.fr.data.impl.DBTableData"}
    )
    sub(ds, "Parameters")
    sub(ds, "Attributes", maxMemRowCount="-1")
    sub(
        sub(ds, "Connection", {"class": "com.fr.data.impl.NameDatabaseConnection"}), "DatabaseName"
    ).text = connection
    sub(ds, "Query").text = sql
    report = sub(doc, "Report", {"class": "com.fr.report.worksheet.WorkSheet", "name": "Report"})
    row = 1 if chart == "table" else 17
    sub(report, "RowHeight", defaultValue="910000").text = ",".join(
        map(str, [1600000] + [700000] * (row - 1) + [1130000, 910000])
    )
    sub(report, "ColumnWidth", defaultValue="3900000").text = ",".join(
        [str(max(3650000, 21800000 // n))] * n
    )
    grid = sub(report, "CellElementList")
    sub(cell(grid, 0, 0, 0, n), "O").text = title
    if chart != "table":
        if category not in columns or value not in columns or category == value:
            raise ValueError("Select distinct category and value from columns")
        container = cell(grid, 0, 1, 2, n)
        container.set("rs", "16")
        container.append(native_chart(chart, title, category, value, columns[value]))
    for j, (field, label) in enumerate(columns.items()):
        sub(cell(grid, j, row, 1), "O").text = label
        data = cell(grid, j, row + 1, 2)
        obj = sub(data, "O", t="DSColumn")
        sub(obj, "Attributes", dsName="ds1", columnName=field)
        sub(obj, "Complex")
        sub(obj, "RG", {"class": "com.fr.report.cell.cellattr.core.group.FunctionGrouper"})
        sub(obj, "Parameters")
        sub(obj, "cellSortAttr")
        sub(data, "Expand", dir="0")
    styles(doc)
    from frstudio.audit import validated_save

    return validated_save(doc, name)


@app.tool()
def fr_revise(
    viewlet: str,
    name: str,
    labels: dict[str, str],
    dataset: str = "",
    connection: str = "",
    sql: str = "",
) -> dict:
    """Save a copy of a trusted CPT/FRM, replacing static labels or one named DB query while preserving aliases."""
    path = inside(viewlet)
    doc = parse(path)
    if any(
        e.get("class", "").endswith("JDBCDatabaseConnection")
        or e.tag.lower() in ("password", "username")
        for e in doc.iter()
    ):
        raise ValueError("Embedded credentials not supported")
    if not labels and not dataset:
        raise ValueError("No changes")
    matched = set()
    for el in doc.iter("O"):
        val = (el.text or "").strip()
        if val and val in labels and not el.get("t") and not len(el):
            el.text = clean(labels[val])
            matched.add(val)
    if set(labels) != matched:
        raise ValueError("Unknown static labels: " + str(set(labels) - matched))
    if dataset or connection or sql:
        datasets = [x for x in doc.findall(".//TableDataMap/TableData") if x.get("name") == dataset]
        if (
            len(datasets) != 1
            or datasets[0].find("Connection/DatabaseName") is None
            or datasets[0].find("Query") is None
        ):
            raise ValueError("Select one named JDBC dataset")
        if datasets[0].find("Parameters/Parameter") is not None or "$" + "{" in datasets[0].findtext(
            "Query", ""
        ):
            raise ValueError(
                "Parameterized SQL cannot be replaced with static SQL. Preserve the filter definitions."
            )
        connection, stmt, fields = prepare(connection, sql)
        for a in doc.findall(".//O[@t='DSColumn']/Attributes"):
            if a.get("dsName") == dataset and a.get("columnName") not in fields:
                raise ValueError("Missing bound column")
        datasets[0].find("Query").text = stmt
        datasets[0].find("Connection/DatabaseName").text = connection
    from frstudio.audit import validated_save

    return validated_save(doc, name, path.suffix.lower())


@app.tool()
def fr_preview(viewlet: str, open_browser: bool = False) -> dict:
    """Local preview URL. HTTP success is not proof of rendered data."""
    path = inside(viewlet)
    parse(path)
    url = link(path.relative_to(root()).as_posix())
    result = {"url": url, "render_verified": False}
    if open_browser:
        import webbrowser

        result["opened"] = webbrowser.open(url)

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect).open(
            url, timeout=6
        ) as response:
            result["http"] = response.status
            result["login"] = "login" in response.read(2000).decode("utf8", "ignore").lower()
    except urllib.error.HTTPError as e:
        result.update(
            http=e.code, login=e.code in (401, 403) or "login" in e.headers.get("Location", "")
        )
    except OSError:
        result["offline"] = True
    return result


def save_config(raw, cfg):
    import os
    import tempfile

    with tempfile.NamedTemporaryFile(dir=CONFIG.parent, delete=False) as f:
        f.write(json.dumps(cfg, ensure_ascii=False, indent=2).encode("utf8"))
    try:
        if CONFIG.read_bytes() != raw:
            raise ValueError("Configuration changed. Retry.")
        os.replace(f.name, CONFIG)
    finally:
        Path(f.name).unlink(missing_ok=True)


_current = None


def target_info(connection, database=""):
    if connection == "@current":
        if not _current:
            raise ValueError("Select a connection first")
        connection = _current
    registered = settings()["connections"]
    if connection not in registered:
        connection, sep, db = connection.partition("/")
        if not sep or database or not db:
            raise ValueError("Unknown target")
        database = db
    kind = registered.get(connection)
    if kind not in dialects:
        raise ValueError("Register the JDBC alias first")
    if database and (
        kind != "mysql" or "/" in connection or not re.fullmatch(r"[\w-]{1,64}", database)
    ):
        raise ValueError("Use a separate named FineReport connection for this database")
    target = connection + ("/" + database if database else "")
    if database and target in registered:
        raise ValueError("Conflicting name")
    return {
        "connection": target,
        "jdbc": connection,
        "dialect": kind,
        "database": database or None,
        "verified": False,
    }


def prepare(connection, sql):
    from sqlglot.optimizer.scope import traverse_scope

    info = target_info(connection)
    stmt, fields = validate(info["jdbc"], sql)
    db = info["database"]
    if db:
        tree = sqlglot.parse_one(stmt, read="mysql")
        for scope in traverse_scope(tree):
            for _, source in scope.selected_sources.values():
                if isinstance(source, exp.Table):
                    if (
                        source.catalog
                        or source.db
                        and source.db != db
                        or not isinstance(source.this, exp.Identifier)
                    ):
                        raise ValueError("Table outside the selected database")
                    source.set("db", exp.to_identifier(db, quoted=True))
        stmt, fields = validate(
            info["jdbc"], tree.sql(dialect="mysql", unsupported_level=sqlglot.ErrorLevel.RAISE)
        )
    return info["jdbc"], stmt, fields


@app.tool()
def list_databases() -> dict:
    """Registered JDBC names only. For live inventory call dbeaver_bridge.list_databases separately."""
    return {
        "connections": settings()["connections"],
        "source": "registered JDBC names",
        "verified": False,
    }


@app.tool()
def switch_database(connection: str, database: str = "") -> dict:
    """Select a JDBC alias and optionally a MySQL database. Pass returned connection to fr_create."""
    global _current
    info = target_info(connection, database)
    _current = info["connection"]
    return info


@app.tool()
def current_database() -> dict:
    """Return this process's selection, not an active JDBC session."""
    return target_info(_current) if _current else {"connection": None}


@app.tool()
def add_connection(connection: str, dialect: str) -> dict:
    """Register an existing Designer JDBC name and SQL dialect locally. No credentials."""
    raw = CONFIG.read_bytes()
    cfg = json.loads(raw)
    if (
        clean(connection) != connection
        or "/" in connection
        or connection == "@current"
        or dialect not in dialects
    ):
        raise ValueError("Invalid alias or dialect")
    if connection in cfg["connections"]:
        raise ValueError("Name exists. Use configure.cmd for replacements")
    cfg["connections"][connection] = dialect
    save_config(raw, cfg)
    return target_info(connection)


@app.tool()
def sync_connections(viewlet: str = "", dialect: str = "", register: str = "") -> dict:
    """Reload settings and discover JDBC references in one trusted template. Only register an explicitly named reference."""
    found = []
    if viewlet:
        found = sorted(
            {
                n.text.strip()
                for n in parse(inside(viewlet)).findall(".//Connection/DatabaseName")
                if n.text and n.text.strip()
            }
        )
    if register:
        if register not in found:
            raise ValueError("No such JDBC reference in template")
        add_connection(register, dialect)
    return dict(list_databases(), references=found)


@app.tool()
def test_connection(connection: str, database: str = "", table: str = "") -> dict:
    """Write a small JDBC verification report and probe its local URL. Confirm the rendered value in FineReport."""
    info = target_info(connection, database)
    sql = "SELECT 1 AS PROBE_OK"
    if info["dialect"] == "oracle":
        sql += " FROM dual"
    if info["database"] or table:
        if info["dialect"] != "mysql" or not re.fullmatch(r"[\w-]{1,64}", table):
            raise ValueError("For cross-database checks supply a simple MySQL table name")
        sql = f"SELECT 1 AS PROBE_OK FROM `{table}` WHERE 1=0 UNION ALL SELECT 1"
    result = fr_create(
        "连接验证", "连接验证", info["connection"], sql, {"PROBE_OK": "连接正常时显示 1"}
    )
    return dict(info, report=result, preview=fr_preview(result["viewlet"]), expected=1)


if __name__ == "__main__":
    # The stdio entry point and package imports must share one settings object.
    sys.modules["report"] = sys.modules[__name__]

from frstudio import audit, catalog, designer, verify

for module in (catalog, audit, designer, verify):
    module.register(app)

if __name__ == "__main__":
    app.run()
