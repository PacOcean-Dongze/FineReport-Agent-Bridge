"""Compose native CPT worksheets. No customer or vendor templates shipped."""

import xml.etree.ElementTree as ET
from typing import Literal

from pydantic import Field, model_validator

import report as fr

from .audit import references, safe_edit, validated_save
from .controls import Filter, Strict, apply_filters, datasets, identifier, jdbc_dataset

sub = ET.SubElement


class Measure(Strict):
    label: str = Field(min_length=1, max_length=64)
    field: str = Field(default="", description="SQL output or server column. Omit for ratio.")
    agg: Literal["sum", "count", "avg", "ratio"] = "sum"
    numerator: int = Field(
        default=0, description="1-based position of an earlier metric or column for ratio"
    )
    denominator: int = 0
    format: Literal["money", "number", "integer", "percent"] = "number"

    @model_validator(mode="after")
    def valid(self):
        fr.clean(self.label)
        if self.agg == "ratio":
            if self.field or min(self.numerator, self.denominator) < 1:
                raise ValueError("Ratios require two 1-based references, no field")
        else:
            identifier(self.field)
        return self


class Column(Measure):
    agg: Literal["group", "detail", "sum", "count", "avg", "ratio"] = "group"


class Chart(Strict):
    kind: Literal["line", "bar", "column", "pie"]
    title: str = Field(min_length=1, max_length=100)
    category: str
    value: str
    label: str = ""
    height: int = Field(default=310, ge=200, le=760)

    @model_validator(mode="after")
    def valid(self):
        if identifier(self.category) == identifier(self.value):
            raise ValueError("Choose distinct chart columns")
        fr.clean(self.title)
        if self.label:
            fr.clean(self.label)
        return self


def make_chart(spec, dataset):
    item = fr.native_chart(spec.kind, spec.title, spec.category, spec.value, spec.label or spec.value)
    visible = item.find(".//Title4VanChart/Title/TitleVisible")
    if visible is not None:
        visible.set("value", "true")
    item.find(".//ChartDefinition/*/TableData/Name").text = dataset
    return item


def ensure_fields(columns, fields):
    if "*" in fields:
        return
    unknown = sorted(set(columns) - set(fields))
    if unknown:
        raise ValueError("Missing output aliases: " + ", ".join(unknown))


def stylebook(doc):
    styles = sub(doc, "StyleList")
    lookup = {}

    def add(key, fg, bg, size, bold=False, fmt=""):
        lookup[key] = len(styles)
        st = sub(styles, "Style", horizontal_alignment="0", vertical_alignment="0", imageLayout="1")
        if fmt:
            sub(
                st, "Format", {"class": "com.fr.base.CoreDecimalFormat", "roundingMode": "6"}
            ).text = fmt
        font = sub(st, "FRFont", name="微软雅黑", style=str(int(bold)), size=str(size))
        for tag, hexcolor in [
            (sub(font, "foreground"), fg),
            (sub(sub(st, "Background", name="ColorBackground"), "color"), bg),
        ]:
            sub(tag, "FineColor", color=str(int(hexcolor, 16) - 16777216), hor="-1", ver="-1")

    add("title", "FFFFFF", "12304C", 128, True)
    add("caption", "11665D", "D9F1ED", 83, True)
    add("header", "FFFFFF", "08756F", 82, True)
    add("plain", "233F59", "F1F6FA", 77)
    add("chart", "143751", "FFFFFF", 78)
    for key, pattern in {
        "money": "#,##0.00",
        "number": "#,##0.##",
        "integer": "#,##0",
        "percent": "0.00%",
    }.items():
        add("kpi_" + key, "075950", "F0FAF7", 121, True, pattern)
        add(
            key,
            "085A54" if key == "money" else "16334F",
            "E5F4F2" if key == "money" else "F1F6FA",
            80,
            key == "money",
            pattern,
        )
    return lookup


def value(cell, spec, dataset, refs):
    if spec.agg == "ratio":
        if max(spec.numerator, spec.denominator) > len(refs):
            raise ValueError("Ratio must refer to earlier fields")
        a, b = refs[spec.numerator - 1], refs[spec.denominator - 1]
        sub(
            sub(cell, "O", {"t": "XMLable", "class": "com.fr.base.Formula"}), "Attributes"
        ).text = f"=IF({b}<>0,{a}/{b},0)"
        return
    obj = sub(cell, "O", t="DSColumn")
    sub(obj, "Attributes", dsName=dataset, columnName=spec.field)
    sub(obj, "Complex")
    grouped = spec.agg in ("group", "detail")
    rg = sub(
        obj,
        "RG",
        {
            "class": "com.fr.report.cell.cellattr.core.group."
            + ("FunctionGrouper" if grouped else "SummaryGrouper")
        },
    )
    if spec.agg == "detail":
        sub(rg, "Attr", divideMode="1")
    if not grouped:
        fn = {"sum": "Sum", "count": "Count", "avg": "Average"}[spec.agg]
        sub(rg, "FN").text = f"com.fr.data.util.function.{fn}Function"
    sub(obj, "Parameters")
    sub(obj, "cellSortAttr")
    if grouped:
        sub(cell, "Expand", dir="0")


def fr_create_dashboard(
    name: str,
    title: str,
    columns: list[Column],
    server_dataset: str = "",
    connection: str = "",
    sql: str = "",
    filters: list[Filter] | None = None,
    metrics: list[Measure] | None = None,
    charts: list[Chart] | None = None,
    detail_title: str = "分组明细",
) -> dict:
    """Build a CPT with up to 4 KPIs, 6 native charts, 12 filters and a grouped table. Use server_dataset OR connection+SQL. Ratio references are 1-based."""
    filters, metrics, charts = filters or [], metrics or [], charts or []
    n = len(columns)
    if not 1 <= n <= 24 or len(metrics) > min(4, n) or len(charts) > 6:
        raise ValueError("Invalid column, KPI or chart count")
    if columns[0].agg not in ("group", "detail"):
        raise ValueError("Choose a grouping or detail column first")
    if bool(server_dataset) == bool(sql):
        raise ValueError("Choose one server_dataset or a SELECT")
    book = ET.Element("WorkBook", xmlVersion="20211223", releaseVersion="11.5.0")
    dataset = fr.clean(server_dataset) if server_dataset else "ds1"
    if sql:
        _, fields = jdbc_dataset(book, dataset, connection, sql)
        used = [c.field for c in [*metrics, *columns] if c.field]
        ensure_fields(used + [k for c in charts for k in (c.category, c.value)], fields)
    if server_dataset:
        from .catalog import metadata

        hints = metadata()[1].get(dataset, {})
        if not connection:
            connection = hints.get("connection", "")
    if any("opts_" + f.name == dataset for f in filters):
        raise ValueError("Dictionary name conflicts with main dataset")
    rep = sub(book, "Report", {"class": "com.fr.report.worksheet.WorkSheet", "name": "Report"})
    heights = [48] + ([32, 44] if metrics else []) + [chart.height for chart in charts] + [36, 36, 32]
    sub(rep, "RowHeight", defaultValue="850000").text = ",".join(str(i * 38100) for i in heights)
    width = max(140, 960 // n)
    widths = [width] * n
    if n > 1 and width < 216:
        widths[0] += min(76, (width - 108) * (n - 1))
        for i in range(1, n):
            widths[i] -= (widths[0] - width) // (n - 1)
    sub(rep, "ColumnWidth", defaultValue="3600000").text = ",".join(str(i * 38100) for i in widths)
    grid = sub(rep, "CellElementList")
    # One screen-oriented page for the charts and a typical first group of rows.
    page = sub(
        sub(sub(rep, "ReportAttrSet"), "ReportSettings", headerHeight="0", footerHeight="0"),
        "PaperSetting",
    )
    sub(
        page,
        "PaperSize",
        width=str((sum(widths) + 92) * 38100),
        height=str((sum(heights) + 32 * 32 + 120) * 38100),
    )
    sub(page, "Margin", top="609600", left="914400", bottom="609600", right="914400")
    styles = stylebook(book)

    def cell(col, row, style, span=1):
        return fr.cell(grid, col, row, styles[style], span)

    def caption(col, row, style, label, span=1):
        sub(cell(col, row, style, span), "O").text = fr.clean(label)

    caption(0, 0, "title", title, n)
    refs = []
    for j, m in enumerate(metrics):
        start, end = j * n // len(metrics), (j + 1) * n // len(metrics)
        caption(start, 1, "caption", m.label, end - start)
        value(cell(start, 2, "kpi_" + m.format, end - start), m, dataset, refs)
        refs.append(chr(65 + start) + "3")
    row = 3 if metrics else 1
    for chart in charts:
        cell(0, row, "chart", n).append(make_chart(chart, dataset))
        row += 1
    caption(0, row, "title", detail_title, n)
    refs = []
    for j, col in enumerate(columns):
        caption(j, row + 1, "header", col.label)
        c = cell(j, row + 2, "plain" if col.agg in ("group", "detail") else col.format)
        value(c, col, dataset, refs)
        if j:
            expand = c.find("Expand")
            if expand is None:
                expand = sub(c, "Expand")
            expand.attrib.update(leftParentDefault="false", left=refs[0])
        refs.append(chr(65 + j) + str(row + 3))
    apply_filters(book, filters, dataset, connection)
    sub(book, "ReportFitAttr", fitStateInPC="1", fitFont="false")
    sub(book, "PreviewType", PreviewType="0")
    result = validated_save(book, name)
    return dict(
        result,
        kpi_cells=([chr(65 + (j * n // len(metrics))) + "3" for j in range(len(metrics))]),
        dataset=dataset,
    )


def fr_upsert_param(viewlet: str, name: str, dataset: str, parameter: Filter) -> dict:
    """Add or update a native filter, its template default and local dataset parameter. Server dataset definitions stay untouched."""
    doc, ext = safe_edit(viewlet)
    if dataset not in datasets(doc) and dataset not in references(doc):
        raise ValueError("Choose a referenced dataset")
    apply_filters(doc, [parameter], dataset, creating=False)
    return validated_save(doc, name, ext)


def fr_create_dataset(viewlet: str, name: str, dataset: str, connection: str, sql: str) -> dict:
    """Add a uniquely named local JDBC dataset to a CPT. Does not create a shared server dataset."""
    doc, ext = safe_edit(viewlet)
    if ext != ".cpt" or dataset in references(doc):
        raise ValueError("New CPT dataset name required")
    jdbc_dataset(doc, dataset, connection, sql)
    return validated_save(doc, name, ext)


def fr_bind_server_dataset(viewlet: str, name: str, source: str, server_dataset: str) -> dict:
    """Rebind native columns and associated dataset charts. Keep local SQL definitions intact in the copy."""
    doc, ext = safe_edit(viewlet)
    server_dataset = fr.clean(server_dataset)
    if server_dataset in datasets(doc) or source == server_dataset:
        raise ValueError("Choose a distinct server dataset")
    count = 0
    for node in doc.findall(".//O[@t='DSColumn']/Attributes"):
        if node.get("dsName") == source:
            node.set("dsName", server_dataset)
            count += 1
    for node in doc.findall(".//ChartDefinition/*/TableData/Name"):
        if (node.text or "").strip() == source:
            node.text = server_dataset
            count += 1
    if not count:
        raise ValueError("No matching column or chart")
    return dict(validated_save(doc, name, ext), bindings_changed=count)


def fr_create_chart(viewlet: str, name: str, dataset: str, chart: Chart, sheet: int = 0) -> dict:
    """Append one native dataset chart below a CPT sheet. Sheet indices start at zero."""
    doc, ext = safe_edit(viewlet)
    reports = doc.findall("Report")
    if ext != ".cpt" or not 0 <= sheet < len(reports):
        raise ValueError("Expected an existing CPT sheet")
    if dataset not in datasets(doc) and dataset not in references(doc):
        raise ValueError("Unknown dataset")
    rep = reports[sheet]
    grid = rep.find("CellElementList")
    heights = rep.find("RowHeight")
    if grid is None or heights is None:
        raise ValueError("Unsupported worksheet")
    y = max((int(x.get("r", "0")) + int(x.get("rs", "1")) for x in grid.findall("C")), default=0)
    n = max((int(x.get("c", "0")) + int(x.get("cs", "1")) for x in grid.findall("C")), default=1)
    if y > 50000 or n > 256:
        raise ValueError("Worksheet too large")
    rows = (heights.text or "").strip().rstrip(",").split(",") if (heights.text or "").strip() else []
    rows += [heights.get("defaultValue", "910000")] * max(0, y + 1 - len(rows))
    rows[y] = str(chart.height * 38100)
    heights.text = ",".join(rows)
    cell = fr.cell(grid, 0, y, 0, n)
    cell.attrib.pop("s")
    sub(cell, "Expand", leftParentDefault="false", upParentDefault="false")
    cell.insert(0, make_chart(chart, dataset))
    return validated_save(doc, name, ext)


def register(app):
    for fn in (
        fr_create_dashboard,
        fr_upsert_param,
        fr_create_dataset,
        fr_bind_server_dataset,
        fr_create_chart,
    ):
        app.tool()(fn)
