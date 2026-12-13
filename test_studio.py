"""Offline checks on disposable synthetic templates and fake metadata only."""

import asyncio
import json
import sqlite3
import tempfile
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch
from xml.etree import ElementTree as E

import report as fr
from frstudio import audit, catalog, designer, verify
from frstudio.controls import Filter

BASE = Path(__file__).resolve().parent


class StudioTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.root = base / "WEB-INF" / "reportlets"
        self.root.mkdir(parents=True)
        cfg = base / "config.json"
        cfg.write_text(
            json.dumps(
                {
                    "reportlets": str(self.root),
                    "connections": {"SalesMySQL": "mysql", "demo": "sqlite"},
                    "preview": "http://localhost:8075/webroot/decision/view/report",
                }
            ),
            encoding="utf8",
        )
        c = patch.object(fr, "CONFIG", cfg)
        c.start()
        self.addCleanup(c.stop)
        self.old = fr._current
        fr._current = None
        self.addCleanup(setattr, fr, "_current", self.old)
        for k in ("line", "bar"):
            path = self.root / "doc" / "Chart" / fr.charts[k]
            path.parent.mkdir(parents=True)
            path.write_text(
                '<WorkBook><CellElementList><C><O t="CC"><ChartDefinition><Data><TableData><Name>stub</Name></TableData><CategoryName/><ChartSummaryColumn/></Data></ChartDefinition></O></C></CellElementList></WorkBook>',
                encoding="utf8",
            )

    def build(self, server=False):
        file = "server-dashboard.json" if server else "dashboard.json"
        args = json.loads((BASE / "examples" / file).read_text("utf8"))
        result = asyncio.run(fr.app.call_tool("fr_create_dashboard", args))
        return json.loads(result[0].text)

    def test_dashboard(self):
        result = self.build()
        info = audit.fr_inspect_template(result["viewlet"], True)
        self.assertEqual(result["kpi_cells"], ["A3", "C3", "E3"])
        self.assertEqual(len(info["charts"]), 2)
        self.assertEqual(set(info["datasets"][0]["parameters"]), set(info["parameters"]))
        self.assertEqual(len(info["parameters"]), 4)
        self.assertIn("FIND_IN_SET", info["datasets"][0]["sql"])
        self.assertIn("NULLIF", info["datasets"][0]["sql"])
        doc = E.parse(result["file"])
        for x in doc.iter("RAAttr"):
            self.assertFalse(x.get("start") or x.get("end"))
        self.assertEqual(["SalesMySQL"] * 3, [x.text for x in doc.iter("DatabaseName")])
        self.assertEqual(audit.fr_validate_template(result["viewlet"])["errors"], [])
        self.assertIn("_v2.cpt", self.build()["file"])
        with self.assertRaises(ValueError):
            fr.fr_revise(
                result["viewlet"], "bad", {}, "ds1", "SalesMySQL", "SELECT store_name FROM sales"
            )

    def test_server_binding(self):
        report = self.build(True)
        spec = audit.fr_inspect_template(report["viewlet"])
        self.assertEqual(spec["server_references"][0]["name"], "StoreSales")
        copy = designer.fr_bind_server_dataset(report["viewlet"], "Copy", "StoreSales", "Revenue")
        self.assertGreaterEqual(copy["bindings_changed"], 7)
        info = audit.fr_inspect_template(copy["viewlet"])
        self.assertTrue(all(c["dataset"] == "Revenue" for c in info["charts"]))
        self.assertEqual([d["name"] for d in info["datasets"]], ["opts_store_code", "opts_region_name"])
        self.assertEqual(audit.fr_inspect_template(report["viewlet"]), spec)

    def test_patch_chain(self):
        draft = fr.fr_create(
            "demo",
            "Orders",
            "demo",
            "SELECT 'East' AS area, 4 AS sales",
            {"area": "Area", "sales": "Sales"},
        )
        a = designer.fr_create_dataset(
            draft["viewlet"],
            "options",
            "choices",
            "demo",
            "SELECT 'East' AS opt_key, 'East' AS opt_label",
        )
        f = Filter(
            name="area_filter", label="Area", kind="combo", field="area", options_dataset="choices"
        )
        b = designer.fr_upsert_param(a["viewlet"], "filter", "ds1", f)
        g = Filter(name="keyword", label="Find", kind="text", field="area", op="contains")
        c = designer.fr_upsert_param(b["viewlet"], "search", "ds1", g)
        d = designer.fr_upsert_param(
            c["viewlet"], "change", "ds1", g.model_copy(update={"field": "", "default": "East"})
        )
        js = audit.fr_patch_js_event(d["viewlet"], "click", "keyword", "area_filter", "clear")
        self.assertEqual(audit.fr_inspect_template(js["viewlet"])["events"][0]["event"], "afteredit")
        with self.assertRaises(ValueError):
            audit.fr_patch_js_event(js["viewlet"], "collision", "keyword", "area_filter", "clear")
        plus = designer.fr_create_chart(
            js["viewlet"],
            "chart",
            "ds1",
            designer.Chart(kind="line", title="Trend", category="area", value="sales"),
        )
        self.assertEqual(fr.fr_inspect(plus["viewlet"])["chart_count"], 1)
        copy = audit.fr_clone_template(plus["viewlet"], "copy")
        self.assertEqual(
            audit.fr_inspect_template(copy["viewlet"])["parameters"], ["area_filter", "keyword"]
        )

    def test_invalid(self):
        path = self.root / "bad.cpt"
        for raw in (
            "<broken",
            "<!DOCTYPE x><x/>",
            "<WorkBook><Report/><password>bad</password></WorkBook>",
        ):
            path.write_text(raw, encoding="utf8")
            self.assertFalse(audit.fr_validate_template("bad.cpt")["passed"])
        with self.assertRaises(ValueError):
            audit.fr_clone_template("bad.cpt", "no")
        with self.assertRaises(ValueError):
            Filter(name="s", kind="date", default="2025-02-29", label="Date")
        with self.assertRaises(ValueError):
            Filter(name="x", label="text", kind="text", field="a;bad")
        with self.assertRaises(ValueError):
            fr.inside("../bad.cpt")
        with self.assertRaises(ValueError):
            fr.inside(str(path))
        r = self.build()
        for params in ({"op": "write"}, {"date_end": "x&op=write"}, {"store_code": "x' OR 1=1"}):
            with self.assertRaises(ValueError):
                verify.preview_url(r["viewlet"], params)
        with self.assertRaises(ValueError):
            designer.fr_create_chart(
                r["viewlet"],
                "fail",
                "ds1",
                designer.Chart(kind="line", title="x", category="no", value="missing"),
            )
        self.assertFalse((self.root / "AgentReports/fail.cpt").exists())

    def test_discovery(self):
        d = self.root.parent / "embed/finedb"
        d.mkdir(parents=True)
        src = d / "db.script"
        original = r"""INSERT INTO FINE_CONF_ENTITY VALUES('ConnectionConfig.connections.sales.driver','com.mysql.jdbc.Driver')
INSERT INTO FINE_CONF_ENTITY VALUES('ConnectionConfig.connections.sales.url','jdbc:mysql://private-host?password=NEVER')
INSERT INTO FINE_CONF_ENTITY VALUES('ConnectionConfig.connections.sales.password','NEVER')
INSERT INTO FINE_CONF_ENTITY VALUES('TableDataConfig.tableDatas.\u4e2d.database.name','sales')
INSERT INTO FINE_CONF_ENTITY VALUES('TableDataConfig.tableDatas.\u4e2d.query','SELECT sku FROM t WHERE code=$PARAM')
""".replace("$PARAM", "$" + "{code}")
        src.write_text(original, encoding="utf8")
        result = catalog.fr_discover_connections()
        info = catalog.fr_list_server_datasets()
        self.assertEqual(
            result["discovered"], [{"name": "sales", "dialect": "mysql", "registered": False}]
        )
        self.assertEqual(
            info["datasets"], [{"name": "中", "connection": "sales", "parameter_hints": ["code"]}]
        )
        self.assertNotIn("NEVER", str(result) + str(info))
        self.assertNotIn("private-host", str(result))
        self.assertEqual(src.read_text("utf8"), original)

    def test_dry_run(self):
        p = self.root.parent.parent / "help/FRDemo.db"
        p.parent.mkdir()
        con = sqlite3.connect(p)
        con.execute("create table t(a int)")
        con.executemany("insert into t values(?)", [(1,), (2,)])
        con.commit()
        con.close()
        self.assertEqual(catalog.fr_db_dry_run("SELECT a FROM t ORDER BY a", 1)["rows"], [[1]])
        for sql in ("DELETE FROM t", "SELECT 1; SELECT 2", "ATTACH 'other.db' AS aux"):
            with self.assertRaises(ValueError):
                catalog.fr_db_dry_run(sql)

    def test_diagnostics(self):
        self.assertEqual(verify.diagnose(200, "", "11300001"), "LOGIN_OR_PERMISSION")
        self.assertEqual(verify.diagnose(200, "", "31300013"), "JDBC_ALIAS_NOT_FOUND")
        self.assertFalse(verify.compare({}, {"A3": 0})["matched"])
        self.assertFalse(verify.compare({"A3": "0"}, {"A3": 5})["matched"])
        self.assertTrue(verify.compare({"A3": "7,991,255.58"}, {"A3": "7991255.58"})["matched"])
        self.assertTrue(verify.compare({"A3": "5.01"}, {"A3": "5.00"}, 0.01)["matched"])
        self.assertEqual(len(asyncio.run(fr.app.list_tools())), 29)
        self.assertEqual(len(asyncio.run(fr.app.list_resources())), 3)


if __name__ == "__main__":
    main()
