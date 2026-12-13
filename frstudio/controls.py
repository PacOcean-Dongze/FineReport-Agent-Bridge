"""Native FineReport parameter panels, bounded parameter types and query filters."""

import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, time
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

import report as fr

sub = ET.SubElement


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Filter(Strict):
    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z_0-9]{0,47}$")
    label: str = Field(min_length=1, max_length=70)
    kind: Literal["date", "text", "combo", "multi"]
    default: str = Field(default="", max_length=100)
    field: str = Field(
        default="", description="Output alias for a local query. Omit when binding a server parameter."
    )
    op: Literal["eq", "from", "through", "contains"] = "eq"
    options_sql: str = Field(
        default="", description="Single SELECT with aliases opt_key and opt_label for dropdowns"
    )
    options_connection: str = ""
    key_mode: Literal["plain", "quoted"] = Field(
        default="plain",
        description="quoted only for existing server datasets expecting a MySQL IN list of quoted codes",
    )
    options_dataset: str = Field(
        default="", description="Alternative existing dataset exposing opt_key and opt_label"
    )

    @model_validator(mode="after")
    def check(self):
        if self.name.lower().startswith("fine_") or self.name.lower() in (
            "para",
            "viewlet",
            "op",
            "sessionid",
            "formsubmit0",
            "format",
            "reportlet",
        ):
            raise ValueError("Reserved parameter")
        fr.clean(self.label)
        if self.default:
            fr.clean(self.default)
        if self.kind == "date" and self.default:
            date.fromisoformat(self.default)
        if self.field:
            identifier(self.field)
        if self.op in ("from", "through") and self.kind != "date":
            raise ValueError("Range requires date")
        if self.op == "contains" and self.kind != "text":
            raise ValueError("Search requires text")
        if self.key_mode == "quoted" and (self.kind != "multi" or self.field or not self.options_sql):
            raise ValueError("Quoted values require a server multi-select and options_sql")
        if self.kind in ("multi", "combo"):
            if bool(self.options_sql) == bool(self.options_dataset):
                raise ValueError("Provide one options_sql or options_dataset")
        elif self.options_sql or self.options_dataset or self.options_connection:
            raise ValueError("Only dropdowns have dictionaries")
        return self


def identifier(name):
    if not re.fullmatch(r"[^\W\d]\w{0,63}", name):
        raise ValueError("Use a simple column alias")
    return name


def child(parent, tag, **kwargs):
    x = parent.find(tag)
    return x if x is not None else sub(parent, tag, kwargs)


def data_map(doc):
    m = doc.find("TableDataMap")
    if m is None:
        m = ET.Element("TableDataMap")
        doc.insert(0, m)
    return m


def datasets(doc):
    return {x.get("name"): x for x in doc.findall(".//TableDataMap/TableData")}


def jdbc_dataset(doc, name, connection, sql):
    if fr.clean(name) != name or name in datasets(doc):
        raise ValueError("Expected a unique local dataset name")
    jdbc, stmt, fields = fr.prepare(connection, sql)
    ds = sub(data_map(doc), "TableData", {"name": name, "class": "com.fr.data.impl.DBTableData"})
    sub(ds, "Parameters")
    sub(ds, "Attributes", maxMemRowCount="-1")
    sub(
        sub(ds, "Connection", {"class": "com.fr.data.impl.NameDatabaseConnection"}), "DatabaseName"
    ).text = jdbc
    sub(ds, "Query").text = stmt
    return ds, fields


def define(parent, f):
    params = [
        p
        for p in parent.findall("Parameter")
        if p.find("Attributes") is not None and p.find("Attributes").get("name") == f.name
    ]
    if len(params) > 1:
        raise ValueError("Duplicate parameter")
    if params:
        node = params[0]
        for old in node.findall("O"):
            node.remove(old)
    else:
        node = sub(parent, "Parameter")
        sub(node, "Attributes", name=f.name)
    sub(node, "O").text = f.default


def filter_query(ds, f):
    """Bind only generated expressions. Never let template callers submit raw FR macros."""
    from sqlglot import exp

    query = ds.find("Query")
    if query is None:
        raise ValueError("Only local JDBC SELECT datasets are supported")
    sql = query.text.strip()
    jdbc = ds.findtext("Connection/DatabaseName", "").strip()
    dialect = fr.settings()["connections"].get(jdbc)
    if dialect not in fr.dialects:
        raise ValueError("Unknown JDBC connection")
    if not f.field:
        if not re.search(r"\$\{[^{}]*\b" + re.escape(f.name) + r"\b[^{}]*\}", sql):
            raise ValueError("Set field to an output column or select a referenced parameter")
        return
    if re.search(r"\$\{[^{}]*\b" + re.escape(f.name) + r"\b[^{}]*\}", sql):
        raise ValueError("Parameter exists. Omit field to update the control and default only.")
    # Check output fields with controlled, literal stand-ins for previously generated parameters.
    base = re.sub(r"\$\{SUBSTITUTE\(SUBSTITUTE\(\w+,CHAR\(92\),\"\"\),CHAR\(39\),\"''\"\)\}", "x", sql)
    _, fields = fr.validate(jdbc, base)
    if fields == ["*"]:
        from sqlglot import parse_one

        tree = parse_one(base, read=fr.dialects[dialect])
        while fields == ["*"] and isinstance(tree, exp.Select):
            source = tree.args.get("from_")
            if not source or not isinstance(source.this, exp.Subquery) or source.this.alias != "fr_src":
                break
            tree = source.this.this
            fields = tree.named_selects
    if f.field not in fields and "*" not in fields:
        raise ValueError("Missing filter column " + f.field)
    name = exp.to_identifier(f.field, quoted=True).sql(dialect=fr.dialects[dialect])
    col = "fr_src." + name
    param = "'$" + "{SUBSTITUTE(SUBSTITUTE(" + f.name + ',CHAR(92),""),CHAR(39),"\'\'")}' + "'"
    if dialect == "sqlserver":
        param = "N" + param
    if f.kind == "date":
        if dialect == "sqlite":
            expr = f"date({col})"
        elif dialect == "oracle":
            expr = f"TO_CHAR({col},'YYYY-MM-DD')"
        elif dialect == "sqlserver":
            expr = f"CONVERT(char(10),{col},23)"
        else:
            expr = f"CAST({col} AS DATE)"
        op = {"from": ">=", "through": "<=", "eq": "="}[f.op]
        rhs = f"NULLIF({param},'')"
        if dialect in ("mysql", "postgres"):
            rhs = f"CAST({rhs} AS DATE)"
        predicate = f"{expr} {op} {rhs}"
    elif f.kind == "multi":
        if dialect == "mysql":
            predicate = f"FIND_IN_SET({col}, {param}) > 0"
        elif dialect == "sqlserver":
            predicate = f"CHARINDEX(',' + CAST({col} AS nvarchar(4000)) + ',', ',' + {param} + ',') > 0"
        elif dialect == "postgres":
            predicate = f"POSITION(',' || CAST({col} AS TEXT) || ',' IN ',' || {param} || ',') > 0"
        else:
            predicate = f"INSTR(',' || {param} || ',', ',' || {col} || ',') > 0"
    elif f.op == "contains":
        if dialect == "sqlserver":
            predicate = f"CHARINDEX({param}, {col}) > 0"
        elif dialect == "postgres":
            predicate = f"STRPOS({col}, {param}) > 0"
        else:
            predicate = f"INSTR({col}, {param}) > 0"
    else:
        predicate = f"{col} = {param}"
    if (
        dialect == "sqlserver"
        and re.search(r"\border\s+by\b", sql, re.IGNORECASE)
        and not re.search(r"\b(top|offset)\b", sql, re.IGNORECASE)
    ):
        raise ValueError("SQL Server requires TOP or OFFSET when nesting ORDER BY")
    query.text = f"SELECT * FROM ({sql}) fr_src WHERE (NULLIF({param},'') IS NULL OR {predicate})"


def panel(doc):
    p = doc.find("ReportParameterAttr")
    if p is not None:
        layout = p.find("ParameterUI/Layout")
        if layout is None or not layout.get("class", "").endswith(
            ("WParameterLayout", "WAbsoluteLayout")
        ):
            raise ValueError("Unsupported parameter layout")
        return p, layout
    p = ET.Element("ReportParameterAttr")
    style = doc.find("StyleList")
    doc.insert(list(doc).index(style) if style is not None else len(doc), p)
    sub(
        p,
        "Attributes",
        showWindow="true",
        delayPlaying="false",
        windowPosition="1",
        align="0",
        useParamsTemplate="true",
    )
    sub(p, "PWTitle").text = "筛选条件"
    ui = sub(p, "ParameterUI", {"class": "com.fr.form.main.parameter.FormParameterUI"})
    sub(ui, "Parameters")
    layout = sub(ui, "Layout", {"class": "com.fr.form.ui.container.WParameterLayout"})
    sub(layout, "WidgetName", name="para")
    sub(layout, "WidgetAttr", description="")
    sub(layout, "Margin", top="0", left="0", bottom="0", right="0")
    sub(layout, "LCAttr", vgap="0", hgap="0", compInterval="0")
    sub(layout, "MobileWidgetList")
    sub(layout, "Display", display="true")
    sub(layout, "DelayDisplayContent", delay="false")
    sub(layout, "UseParamsTemplate", use="true")
    sub(layout, "Design_Width", design_width="960")
    sub(ui, "DesignAttr", width="960", height="78")
    return p, layout


def box(layout, cls, name, x, y, width, height):
    w = ET.Element("Widget", {"class": "com.fr.form.ui.container.WAbsoluteLayout$BoundsWidget"})
    before = layout.find("MobileWidgetList")
    layout.insert(list(layout).index(before) if before is not None else len(layout), w)
    iw = sub(w, "InnerWidget", {"class": cls})
    sub(iw, "WidgetName", name=name)
    sub(iw, "WidgetID", widgetID=str(uuid4()))
    sub(iw, "WidgetAttr", description="")
    sub(w, "BoundsAttr", x=str(x), y=str(y), width=str(width), height=str(height))
    if not cls.endswith(".Label"):
        mobile = child(layout, "MobileWidgetList")
        if not any(item.get("widgetName") == name for item in mobile):
            sub(mobile, "Widget", widgetName=name)
    return iw


WIDGETS = {"date": "DateEditor", "text": "TextEditor", "combo": "ComboBox", "multi": "ComboCheckBox"}


def put_value(iw, f):
    val = child(iw, "widgetValue")
    val.clear()
    if f.kind == "date" and f.default:
        day = datetime.combine(date.fromisoformat(f.default), time.min)
        sub(val, "O", t="Date").text = str(int(day.timestamp() * 1000))
    elif not f.default and f.kind in ("multi", "combo"):
        sub(val, "databinding").text = "{}"
    else:
        sub(val, "O").text = f.default


def dictionary(doc, iw, f, connection):
    if f.kind not in ("multi", "combo"):
        return
    name = f.options_dataset or "opts_" + f.name
    if f.options_sql:
        option_sql = f.options_sql
        if f.key_mode == "quoted":
            target = f.options_connection or connection
            if fr.target_info(target)["dialect"] != "mysql":
                raise ValueError("Quoted server list keys need MySQL options")
            _, base, fields = fr.prepare(target, option_sql)
            if not {"opt_key", "opt_label"}.issubset(fields):
                raise ValueError("Dictionary needs opt_key, opt_label")
            option_sql = (
                "SELECT CONCAT(CHAR(39),REPLACE(opt_key,CHAR(39),REPEAT(CHAR(39),2)),CHAR(39)) AS opt_key, "
                f"opt_label FROM ({base}) fr_options ORDER BY opt_label"
            )
        if name in datasets(doc):
            old = datasets(doc)[name]
            jdbc, stmt, fields = fr.prepare(f.options_connection or connection, option_sql)
            if (old.findtext("Query") or "").strip() != stmt or (
                old.findtext("Connection/DatabaseName") or ""
            ).strip() != jdbc:
                raise ValueError("Dictionary already exists. Revise its SQL separately.")
        else:
            _, fields = jdbc_dataset(doc, name, f.options_connection or connection, option_sql)
        if not {"opt_key", "opt_label"}.issubset(fields):
            raise ValueError("Dictionary needs opt_key, opt_label")
    fr.clean(name)
    prev = iw.find("Dictionary")
    if prev is not None:
        iw.remove(prev)
    d = sub(iw, "Dictionary", {"class": "com.fr.data.impl.TableDataDictionary"})
    sub(d, "FormulaDictAttr", kiName="opt_key", viName="opt_label")
    sub(
        sub(sub(d, "TableDataDictAttr"), "TableData", {"class": "com.fr.data.impl.NameTableData"}),
        "Name",
    ).text = name
    child(iw, "DirectEdit").text = "true"
    child(iw, "CustomData").text = "false"
    if f.kind == "multi":
        attr = child(iw, "RAAttr")
        attr.clear()
        attr.attrib.update(isArray="false", delimiter=",")


def apply_filters(doc, filters, dataset, connection="", creating=True):
    if not filters:
        return
    if len(filters) > 12 or len({f.name.casefold() for f in filters}) != len(filters):
        raise ValueError("Expected up to 12 distinct parameters")
    if doc.tag != "WorkBook":
        raise ValueError("Parameter panel editing requires a CPT")
    p, layout = panel(doc)
    ds = datasets(doc).get(dataset)
    if ds is not None:
        connection = connection or ds.findtext("Connection/DatabaseName", "").strip()
    elif not dataset:
        raise ValueError("Select a local or server dataset")
    design = child(p.find("ParameterUI"), "DesignAttr")
    width = max(int(design.get("width", "960")), 960)
    existing = layout.findall("./Widget/InnerWidget")
    top = 0 if creating or not existing else int(design.get("height", "82"))
    count = 0
    for f in filters:
        if ds is not None:
            if f.key_mode == "quoted":
                raise ValueError("Quoted keys are for legacy server datasets only")
            filter_query(ds, f)
            define(child(ds, "Parameters"), f)
        elif f.field:
            raise ValueError("Server filters bind by parameter name only")
        define(p, f)
        items = [
            x
            for x in existing
            if x.find("WidgetName") is not None and x.find("WidgetName").get("name") == f.name
        ]
        cls = "com.fr.form.ui." + WIDGETS[f.kind]
        if items:
            iw = items[0]
            if len(items) > 1 or iw.get("class") != cls:
                raise ValueError("Existing widget type mismatch")
            label = layout.find("./Widget/InnerWidget/WidgetName[@name='lbl_" + f.name + "']/..")
            if label is not None:
                child(child(label, "widgetValue"), "O").text = f.label
        else:
            x = 12 + (count % 4) * 204
            y = top + (count // 4) * 74
            label = box(layout, "com.fr.form.ui.Label", "lbl_" + f.name, x, y + 3, 197, 25)
            sub(sub(label, "widgetValue"), "O").text = f.label
            sub(label, "LabelAttr", verticalcenter="true", textalign="2", autoline="true")
            sub(label, "FRFont", name="微软雅黑", style="1", size="76")
            iw = box(layout, cls, f.name, x, y + 31, 192, 32)
            if f.kind == "text":
                sub(iw, "TextAttr")
            if f.kind == "date":
                sub(iw, "DateAttr")
            count += 1
        dictionary(doc, iw, f, connection)
        put_value(iw, f)
    if not any(i.get("class", "").endswith(".FormSubmitButton") for i in existing):
        submit = box(
            layout, "com.fr.form.parameter.FormSubmitButton", "formSubmit0", 832, top + 31, 112, 32
        )
        sub(submit, "Text").text = "查询"
        sub(submit, "Hotkeys").text = "enter"
    if count:
        design.attrib.update(width=str(width), height=str(top + ((count + 3) // 4) * 74 + 6))
        child(layout, "Design_Width").set("design_width", str(width))
