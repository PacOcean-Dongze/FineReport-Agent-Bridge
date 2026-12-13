"""Read-only, best-effort metadata from FineReport's embedded FineDB."""

import json
import re
import sqlite3
import time
from contextlib import closing

import report as fr

RECORD = re.compile(
    r"^INSERT INTO FINE_CONF_(CLASSNAME|ENTITY) VALUES\('"
    r"(ConnectionConfig\.connections|TableDataConfig\.tableDatas)"
    r"([^']*)','(.*)'\)\s*;?\s*$"
)
DRIVERS = (
    ("mariadb", "mysql"),
    ("mysql", "mysql"),
    ("sqlserver", "sqlserver"),
    ("jtds", "sqlserver"),
    ("oracle", "oracle"),
    ("postgres", "postgres"),
    ("sqlite", "sqlite"),
)


def decode(s):
    return re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), s.replace("''", "'"))


def metadata(reportlets=None):
    # Never output connection strings, credentials, SQL text or literal parameter values.
    reportlets = reportlets or fr.root()
    folder = reportlets.parent / "embed" / "finedb"
    conns = {}
    datasets = {}
    sources = []
    notices = []
    if not folder.resolve().is_relative_to(reportlets.parent):
        raise ValueError("Unexpected FineDB directory")
    for filename in ("db.script", "db.log"):
        path = folder / filename
        if not path.is_file() or path.is_symlink():
            continue
        if path.stat().st_size > 128 * 1024 * 1024:
            notices.append(filename + " too large")
            continue
        try:
            with path.open("r", encoding="utf-8-sig", errors="replace") as stream:
                for line in stream:
                    if not line.startswith("INSERT INTO FINE_CONF_") or len(line) > 524288:
                        continue
                    if (
                        "ConnectionConfig.connections" not in line
                        and "TableDataConfig.tableDatas" not in line
                    ):
                        continue
                    m = RECORD.match(line)
                    if m is None:
                        continue
                    record, group, tail, raw = m.groups()
                    items = conns if group.startswith("Connection") else datasets
                    if not tail:
                        try:
                            names = json.loads(decode(raw))
                        except ValueError:
                            continue
                        if isinstance(names, list):
                            for name in names:
                                if isinstance(name, str):
                                    items.setdefault(name, {})
                        continue
                    key = decode(tail[1:])
                    if record == "CLASSNAME":
                        if "." not in key and raw.startswith("com.fr."):
                            items.setdefault(key, {})
                        continue
                    if items is conns:
                        alias, _, attr = key.rpartition(".")
                        if attr not in ("driver", "url") or not alias:
                            continue
                        hint = raw[:128].lower()
                        kind = next((v for token, v in DRIVERS if token in hint), None)
                        info = items.setdefault(alias, {})
                        if kind:
                            info["dialect"] = kind
                    elif key.endswith(".database.name"):
                        datasets.setdefault(key[:-14], {})["connection"] = decode(raw)
                    elif key.endswith(".query"):
                        q = decode(raw)
                        names = re.findall(
                            r"\$\{\s*([\w]+)\s*\}|\blen\(\s*([\w]+)\s*\)", q, re.IGNORECASE
                        )
                        datasets.setdefault(key[:-6], {})["parameter_hints"] = sorted(
                            {a or b for a, b in names}
                        )
            sources.append(filename)
        except OSError:
            notices.append(filename + " is not readable")
    return conns, datasets, sources, notices


def connection_hints(reportlets):
    return {k: v.get("dialect", "?") for k, v in metadata(reportlets)[0].items() if k.isprintable()}


def fr_discover_connections() -> dict:
    """Find FineDB connection names and inferred dialects. Read only, never auto-register."""
    conns, _, sources, notes = metadata()
    registered = fr.settings()["connections"]
    return {
        "discovered": [
            {"name": k, "dialect": v.get("dialect"), "registered": k in registered}
            for k, v in sorted(conns.items())
        ],
        "registered": registered,
        "sources": sources,
        "notices": notes,
        "verified": False,
    }


def fr_list_server_datasets(keyword: str = "", offset: int = 0) -> dict:
    """List server dataset names, JDBC aliases and inferred parameter names. Definitions may be stale."""
    if offset < 0:
        raise ValueError("Negative offset")
    _, datasets, sources, notes = metadata()
    items = [
        dict(name=k, **v) for k, v in sorted(datasets.items()) if keyword.casefold() in k.casefold()
    ]
    return {
        "datasets": items[offset : offset + 100],
        "total": len(items),
        "sources": sources,
        "notices": notes,
        "verified": False,
    }


def fr_db_dry_run(sql: str, limit: int = 20) -> dict:
    """Execute a bounded read-only SELECT on the local bundled FRDemo.db only. For JDBC use DBeaver MCP."""
    webroot = fr.root().parent.parent
    path = (webroot / "help" / "FRDemo.db").resolve()
    if not path.is_relative_to(webroot) or not path.is_file():
        raise ValueError("No bundled SQLite FRDemo.db")
    if not 1 <= limit <= 100:
        raise ValueError("limit is 1 to 100")
    sql, _ = fr.validate_dialect("sqlite", sql)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2_000_000)
        until = time.monotonic() + 4
        conn.set_progress_handler(lambda: int(time.monotonic() > until), 5000)
        cur = conn.execute(sql)
        if len(cur.description) > 100:
            raise ValueError("Choose fewer columns")
        rows = []
        clipped = False
        for row in cur:
            if len(rows) == limit:
                clipped = True
                break
            rows.append([v if v is None or isinstance(v, (int, float)) else str(v)[:300] for v in row])
            if len(str(rows)) > 50000:
                clipped = True
                break
        return {
            "source": "FRDemo.db",
            "columns": [d[0] for d in cur.description],
            "rows": rows,
            "truncated": clipped,
            "executed": True,
        }


def register(app):
    for fn in (fr_discover_connections, fr_list_server_datasets, fr_db_dry_run):
        app.tool()(fn)

    @app.resource("finereport://local/connections")
    def public_connections() -> str:
        """Local JDBC connection names, no credentials."""
        return json.dumps(fr_discover_connections(), ensure_ascii=False)

    @app.resource("finereport://local/datasets")
    def public_datasets() -> str:
        """Local server dataset candidates."""
        return json.dumps(fr_list_server_datasets(), ensure_ascii=False)

    @app.resource("finereport://local/templates")
    def template_index() -> str:
        """First 100 template paths. Use fr_list for additional pages."""
        return json.dumps(fr.fr_list(), ensure_ascii=False)
