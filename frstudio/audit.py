"""Template inventory, diagnostics and narrowly scoped versioned edits."""

import os
import re
import shutil
import subprocess
from typing import Literal
from xml.etree import ElementTree as ET

import sqlglot
from sqlglot import exp

import report as fr

from .catalog import metadata
from .controls import datasets, identifier

SENSITIVE = re.compile(r"(?i)(?:password|passwd|pwd|secret|token|jdbc:|://[^ /]+@|api[_-]?key)")
SCRIPT_RISK = re.compile(
    r"(?i)\b(?:fetch|XMLHttpRequest|WebSocket|eval|Function|sendBeacon|localStorage|sessionStorage|ActiveXObject)\b|document\.cookie|https?://"
)
PARAM = re.compile(
    r"\$\{\s*(?:SUBSTITUTE\(SUBSTITUTE\(|if\s*\(\s*len\s*\(\s*)?([a-zA-Z_]\w*)\s*(?=[,})])",
    re.IGNORECASE,
)
BUILTIN = re.compile(r"""\$\{SUBSTITUTE\(SUBSTITUTE\(\w+,CHAR\(92\),""\),CHAR\(39\),"''"\)\}""")


def credentials(doc):
    return any(
        n.tag.lower() in ("password", "username", "passwd", "pwd")
        or n.get("class", "").endswith("JDBCDatabaseConnection")
        for n in doc.iter()
    )


def safe_edit(viewlet):
    path = fr.inside(viewlet)
    doc = fr.parse(path)
    if credentials(doc):
        raise ValueError("Embedded credentials are not supported")
    return doc, path.suffix.lower()


def references(doc):
    refs = {}

    def add(name, *fields):
        if name:
            refs.setdefault(name.strip(), set()).update(f for f in fields if f)

    for attrib in doc.findall(".//O[@t='DSColumn']/Attributes"):
        add(attrib.get("dsName"), attrib.get("columnName"))
    for d in doc.findall(".//ChartDefinition/*"):
        cat = d.find("CategoryName")
        add(
            d.findtext("TableData/Name"),
            d.get("seriesName"),
            d.get("valueName"),
            cat.get("value") if cat is not None else "",
            *(c.get("name") for c in d.findall("ChartSummaryColumn")),
        )
    for d in doc.findall(".//Dictionary"):
        m = d.find("FormulaDictAttr")
        if m is not None:
            add(d.findtext("TableDataDictAttr/TableData/Name"), m.get("kiName"), m.get("viName"))
    return {n: sorted(cols) for n, cols in refs.items()}


def names(node, path):
    return [a.get("name") for a in node.findall(path) if a.get("name")]


def widgets(doc):
    for w in doc.iter():
        if w.tag in ("InnerWidget", "Widget", "Layout") and w.find("WidgetName") is not None:
            yield w.find("WidgetName").get("name", ""), w


def inspect_doc(doc, include_sql=False):
    refs = references(doc)
    local = datasets(doc)
    sources = []
    for name, ds in local.items():
        sql = ds.findtext("Query", "").strip()
        attrs = {
            "name": name,
            "connection": ds.findtext("Connection/DatabaseName", "").strip(),
            "parameters": names(ds, "./Parameters/Parameter/Attributes"),
            "sql_parameters": sorted(set(PARAM.findall(sql))),
            "bound_fields": refs.get(name, []),
        }
        if include_sql:
            attrs["sql"] = "[redacted]" if SENSITIVE.search(sql) else sql[:8000]
        sources.append(attrs)
    fields = []
    for name, w in widgets(doc):
        fields.append(
            {
                "name": name,
                "type": w.get("class", "").split(".")[-1],
                "dictionary": w.findtext("Dictionary/TableDataDictAttr/TableData/Name", "").strip(),
                "events": [e.get("event") for e in w.findall("Listener")],
            }
        )
    charts = [
        {
            "dataset": c.findtext("TableData/Name", "").strip(),
            "definition": c.tag,
            "series": c.get("seriesName"),
            "value": c.get("valueName"),
            "category": c.find("CategoryName").get("value")
            if c.find("CategoryName") is not None
            else None,
            "measures": names(c, "ChartSummaryColumn"),
        }
        for c in doc.findall(".//ChartDefinition/*")
    ]
    return {
        "root": doc.tag,
        "sheets": names(doc, "./Report"),
        "datasets": sources,
        "server_references": [{"name": k, "fields": v} for k, v in refs.items() if k not in local],
        "parameters": names(doc, "./ReportParameterAttr/Parameter/Attributes")
        + names(doc, "./Parameters/Parameter/Attributes"),
        "widgets": fields[:300],
        "widget_count": len(fields),
        "charts": charts,
        "events": [
            {"event": e.get("event"), "script": e.find("JavaScript") is not None}
            for e in doc.iter("Listener")
        ][:200],
        "cells": len(doc.findall(".//CellElementList/C")),
    }


def fr_inspect_template(viewlet: str, include_sql: bool = False) -> dict:
    """Inspect native datasets, referenced server datasets, controls, chart fields, JS events and parameters. Opt in to bounded SQL only for trusted files."""
    return inspect_doc(fr.parse(fr.inside(viewlet)), include_sql)


def check_scripts(doc):
    scripts = [
        e.findtext("Content", "") for e in doc.iter("JavaScript") if e.findtext("Content", "").strip()
    ]
    if not scripts:
        return "NO_SCRIPTS"
    if len(scripts) > 100 or sum(map(len, scripts)) > 300000:
        return "LIMIT"
    exe = shutil.which("node")
    if not exe:
        return "NODE_NOT_INSTALLED"
    # Parse handler bodies as functions. Node --check never runs them.
    source = "\n".join(f"function handler{i}(){{\n{s}\n}}" for i, s in enumerate(scripts))
    try:
        status = subprocess.run(
            [exe, "--check", "-"],
            check=False,
            input=source.encode("utf-8"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=4,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env={
                k: v
                for k, v in os.environ.items()
                if k.upper() in {"WINDIR", "SYSTEMROOT", "TEMP", "TMP"}
            },
        )
    except (OSError, subprocess.TimeoutExpired):
        return "UNAVAILABLE"
    return "OK" if not status.returncode else "SYNTAX_ERROR"


def audit(doc, ext):
    errors = []
    warnings = []
    info = inspect_doc(doc)
    conns = fr.settings()["connections"]
    if credentials(doc):
        errors.append("EMBEDDED_CREDENTIALS")
    if ext == ".cpt" and (doc.tag != "WorkBook" or doc.find("Report") is None):
        errors.append("INVALID_WORKBOOK")
    if ext == ".frm":
        if doc.find(".//Layout") is None and doc.find(".//Widget") is None:
            warnings.append("CHECK_FRM_LAYOUT")
        for bounds in doc.iter("BoundsAttr"):
            for side in ("width", "height"):
                if bounds.get(side) in ("0", "-1"):
                    warnings.append("CHECK_FRM_DIMENSIONS")
    if len(doc.findall(".//TableDataMap/TableData")) != len(info["datasets"]):
        errors.append("DUPLICATE_DATASET")
    for q in doc.iter("DatabaseName"):
        if not (q.text or "").strip():
            errors.append("EMPTY_JDBC_NAME")
        elif q.text.strip() not in conns:
            warnings.append("UNREGISTERED_JDBC " + q.text.strip())
    controls = set()
    for name, w in widgets(doc):
        if name in controls:
            warnings.append("DUPLICATE_CONTROL " + name)
        controls.add(name)
        ra = w.find("RAAttr")
        if ra is not None and (ra.get("start") or ra.get("end")):
            warnings.append("CHECK_EMPTY_MULTI " + name)
    for n in info["parameters"]:
        if n not in controls:
            warnings.append("PARAM_WITHOUT_WIDGET " + n)
    bindings = references(doc)
    for name, d in datasets(doc).items():
        sql = d.findtext("Query", "").strip()
        if not sql:
            continue
        query = BUILTIN.sub("x", sql)
        for param in set(PARAM.findall(sql)):
            if param not in controls:
                warnings.append("SQL_PARAM_WITHOUT_WIDGET " + param)
            if param not in info["parameters"]:
                warnings.append("NO_TEMPLATE_DEFAULT " + param)
            if param not in names(d, "./Parameters/Parameter/Attributes"):
                warnings.append("NO_DATASET_DEFAULT " + param)
        if "$" + "{" in query:
            warnings.append("MANUAL_DYNAMIC_SQL_REVIEW " + str(name))
            continue
        jdbc = d.findtext("Connection/DatabaseName", "").strip()
        if jdbc in conns:
            try:
                _, fields = fr.validate(jdbc, query)
                tree = sqlglot.parse_one(query, read=fr.dialects[conns[jdbc]])
                while fields == ["*"] and isinstance(tree, exp.Select):
                    source = tree.args.get("from_")
                    if (
                        not source
                        or not isinstance(source.this, exp.Subquery)
                        or source.this.alias != "fr_src"
                    ):
                        break
                    tree = source.this.this
                    fields = tree.named_selects
            except (ValueError, sqlglot.errors.SqlglotError):
                errors.append("UNSUPPORTED_SELECT " + str(name))
                continue
            if "*" not in fields:
                refs = bindings.get(name, [])
                for col in refs:
                    if col.casefold() not in {x.casefold() for x in fields}:
                        errors.append(f"MISSING_COLUMN {name}.{col}")
    if info["server_references"]:
        server = metadata()[1]
        for item in info["server_references"]:
            if item["name"] not in server:
                warnings.append("UNCONFIRMED_SERVER_DATASET " + item["name"])
            for param in server.get(item["name"], {}).get("parameter_hints", []):
                if param not in controls:
                    warnings.append("UNBOUND_SERVER_PARAM " + param)
    for script in doc.iter("JavaScript"):
        code = script.findtext("Content", "")
        if SCRIPT_RISK.search(code):
            warnings.append("REVIEW_EXTERNAL_OR_DYNAMIC_JS")
        if ext == ".frm" and "contentPane." in code:
            warnings.append("CHECK_FRM_CONTENTPANE")
    syntax = check_scripts(doc)
    if syntax == "SYNTAX_ERROR":
        errors.append("JS_SYNTAX")
    elif syntax not in ("NO_SCRIPTS", "OK"):
        warnings.append("JS_CHECK_" + syntax)
    return {
        "js_syntax": syntax,
        "passed": not errors,
        "errors": sorted(set(errors)),
        "warnings": sorted(set(warnings)),
        "render_verified": False,
        "scope": "static XML, references, SELECT policy, JS heuristics",
    }


def fr_validate_template(viewlet: str) -> dict:
    """Static checks only. Review warnings separately. SQL macros and JS are never executed."""
    p = fr.inside(viewlet)
    try:
        doc = fr.parse(p)
    except (ET.ParseError, ValueError, UnicodeError):
        return {
            "passed": False,
            "errors": ["INVALID_OR_UNSUPPORTED_XML"],
            "warnings": [],
            "render_verified": False,
        }
    result = audit(doc, p.suffix.lower())
    raw = p.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        result["warnings"].append("UTF8_BOM")
    if b"\r\n" in raw:
        result["warnings"].append("CRLF")
    if re.search(rb"<DatabaseName>\s*<!\[CDATA\[\s+", raw):
        result["errors"].append("WHITESPACE_IN_JDBC_ALIAS")
    result["passed"] = not result["errors"]
    return result


def validated_save(doc, name, ext=".cpt"):
    checks = audit(doc, ext)
    if not checks["passed"]:
        raise ValueError("Static checks failed: " + str(checks["errors"]))
    return dict(fr.save(doc, name, ext), validation=checks)


def fr_clone_template(viewlet: str, name: str) -> dict:
    """Make an independently versioned copy of a trusted CPT or FRM in AgentReports."""
    doc, ext = safe_edit(viewlet)
    return validated_save(doc, name, ext)


def fr_patch_js_event(
    viewlet: str,
    name: str,
    widget: str,
    target: str,
    action: Literal["clear", "copy", "enable", "disable"],
    event: Literal["afteredit", "stopedit", "click"] = "afteredit",
    replace: bool = False,
) -> dict:
    """Generate a bounded widget event on a trusted CPT. No raw scripts or network calls. Existing handler replacement is opt-in."""
    doc, ext = safe_edit(viewlet)
    if ext != ".cpt":
        raise ValueError("CPT only")
    if action not in ("enable", "disable", "copy", "clear") or event not in (
        "afteredit",
        "stopedit",
        "click",
    ):
        raise ValueError("Unsupported event or action")
    identifier(widget)
    identifier(target)
    if target == widget:
        raise ValueError("Choose a different target")

    def one(key):
        found = [w for n, w in widgets(doc) if n == key]
        if len(found) != 1:
            raise ValueError("Choose one existing widget: " + key)
        return found[0]

    w = one(widget)
    one(target)
    events = [e for e in w.findall("Listener") if e.get("event") == event]
    if events and not replace:
        raise ValueError("Existing listener. Review and pass replace=true to replace it in the copy.")
    if len(events) > 1:
        raise ValueError("Ambiguous event")
    for e in events:
        w.remove(e)
    statement = {
        "clear": "setValue('')",
        "copy": "setValue(this.getValue())",
        "enable": "enable()",
        "disable": "disable()",
    }[action]
    listener = ET.SubElement(w, "Listener", event=event)
    js = ET.SubElement(listener, "JavaScript", {"class": "com.fr.js.JavaScriptImpl"})
    ET.SubElement(js, "Parameters")
    ET.SubElement(
        js, "Content"
    ).text = f"var dest=this.options.form.getWidgetByName('{target}'); if(dest){{dest.{statement};}}"
    return validated_save(doc, name, ext)


def register(app):
    for fn in (fr_inspect_template, fr_clone_template, fr_validate_template, fr_patch_js_event):
        app.tool()(fn)
