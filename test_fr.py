import contextlib
import io
import json
import tempfile
from pathlib import Path

import report as r
import setup_fr as setup

with tempfile.TemporaryDirectory() as d:
    base = Path(d)
    folder = base / "reportlets"
    folder.mkdir()
    r.CONFIG = base / "config.json"
    r.CONFIG.write_text(
        json.dumps(
            {
                "reportlets": str(folder),
                "connections": {k: k for k in r.dialects},
                "preview": "http://localhost:8075/webroot/decision/view/report",
            }
        ),
        encoding="utf8",
    )
    for kind, sql in [
        ("sqlserver", "SELECT TOP 10 area, revenue FROM sales"),
        ("mysql", "SELECT area, revenue FROM sales LIMIT 10"),
        ("oracle", "SELECT area, revenue FROM sales WHERE ROWNUM <= 10"),
    ]:
        spec = {
            "name": "区域汇总",
            "title": "示例 & 汇总",
            "connection": kind,
            "sql": sql,
            "columns": {"area": "分区", "revenue": "销售额"},
        }
        res = r.fr_create(**spec)
        assert r.fr_inspect(res["viewlet"])["columns"] == ["area", "revenue"]
        assert r.fr_check_sql(kind, sql)["executed"] is False
    assert res["viewlet"].endswith("_v3.cpt")
    rev = r.fr_revise(res["viewlet"], "副本", {"分区": "区域"})
    assert "区域" in r.fr_inspect(rev["viewlet"])["labels"]
    assert "分区" in r.fr_inspect(res["viewlet"])["labels"]
    for sql in [
        "DELETE FROM a",
        "SELECT * FROM a; DROP TABLE b",
        "SELECT * INTO x FROM sales",
        "SELECT SLEEP(99)",
    ]:
        try:
            r.validate("mysql", sql)
        except ValueError:
            continue
        raise AssertionError(sql)
    for path in ["../x.cpt", "file.exe"]:
        try:
            r.inside(path)
        except ValueError:
            continue
        raise AssertionError(path)
    assert r.current_database()["connection"] is None
    r.switch_database("mysql", "world")
    info = r.fr_check_sql("@current", "WITH t AS (SELECT Name FROM city) SELECT Name FROM t")
    assert "`world`.city" in info["sql"] and "FROM t" in info["sql"]
    for wrong in ("SELECT Name FROM other.city", "SELECT Name FROM other.db.city"):
        try:
            r.fr_check_sql("@current", wrong)
        except ValueError:
            continue
        raise AssertionError(wrong)
    assert r.current_database()["connection"] == "mysql/world"
    assert r.add_connection("existing", "mysql")["verified"] is False
    data = r.fr_create("城市", "城市", "@current", "SELECT Name FROM city", {"Name": "城市"})
    assert r.sync_connections(data["viewlet"])["references"] == ["mysql"]
    assert "`world`.city" in Path(data["file"]).read_text("utf8")
    r.fr_preview = lambda viewlet: {"render_verified": False}
    assert r.test_connection("mysql", "world", "city")["verified"] is False
    for client, path in setup.CLIENTS.copy().items():
        config = base / client / path.name
        setup.CLIENTS[client] = config
        setup.save(config, "keep = true" if client == "codex" else '{"keep":true}')
        with contextlib.redirect_stdout(io.StringIO()):
            for _ in range(2):
                setup.register(client, {"command": "python", "args": ["report.py"]})
        assert "keep" in config.read_text("utf8")
print("OK: CPT generation, versioning, SQL dialects, path checks, client integration")
