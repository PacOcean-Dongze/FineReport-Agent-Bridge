import asyncio
import json
import os
import shutil
import string
import sys
import tempfile
import time
from pathlib import Path

import tomlkit
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import report as fr

BASE = Path(__file__).resolve().parent
CLIENTS = {
    "codex": Path(os.getenv("CODEX_HOME", Path.home() / ".codex")) / "config.toml",
    "workbuddy": Path.home() / ".workbuddy/mcp.json",
    "gemini": Path.home() / ".gemini/settings.json",
}
KEY = "finereport_bridge"


def save(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists() and p.read_text("utf-8-sig") == text:
        return
    if p.exists():
        shutil.copy2(p, p.with_name(p.name + "." + str(time.time_ns()) + ".bak"))
    with tempfile.NamedTemporaryFile("w", dir=p.parent, encoding="utf8", delete=False) as f:
        f.write(text)
    os.replace(f.name, p)


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2)


def configure():
    cfg = (
        fr.settings()
        if fr.CONFIG.exists()
        else {"connections": {}, "preview": "http://127.0.0.1:8075/webroot/decision/view/report"}
    )
    options = []
    for drive in string.ascii_uppercase:
        for suffix in (
            "FineReport_11.0",
            "BI/FineReport_11.0",
            "Program Files/FineReport_11.0",
            "Program Files/FineReport_11.5",
        ):
            p = Path(drive + ":/") / suffix / "webapps/webroot/WEB-INF/reportlets"
            if p.is_dir():
                options.append(p)
    guess = cfg.get("reportlets", str(options[0]) if options else "")
    raw = (
        input("FineReport 本地 reportlets 文件夹或安装目录 [" + guess + "]：").strip().strip('"')
        or guess
    )
    if not raw:
        raise ValueError("请选择本地工程目录")
    p = Path(raw).resolve()
    if p.name.lower() != "reportlets":
        p = p / "webapps/webroot/WEB-INF/reportlets"
    if not p.is_dir():
        raise ValueError("未找到 reportlets，请检查路径")
    if str(p) != cfg.get("reportlets"):
        cfg["connections"] = {}
    cfg["reportlets"] = str(p)
    cfg["preview"] = (
        input("预览基本地址，不含问号 [" + cfg["preview"] + "]：").strip() or cfg["preview"]
    )
    from frstudio.catalog import connection_hints

    hints = connection_hints(p)
    if hints:
        print("发现的连接候选（请在设计器中确认）", hints)
    print("只引用设计器已有的 JDBC 连接名，请先在 FineReport 中测试连接。这里不输入账号或密码。")
    while True:
        print("当前绑定", cfg["connections"])
        alias = input("输入连接名称，回车结束，移除时输入 -名称：").strip()
        if not alias:
            break
        if alias.startswith("-"):
            cfg["connections"].pop(alias[1:], None)
            continue
        kind = input("1 MySQL  2 SQL Server  3 Oracle  4 PostgreSQL  5 SQLite  请选择：").strip()
        if kind not in ("1", "2", "3", "4", "5"):
            continue
        cfg["connections"][fr.clean(alias)] = list(fr.dialects)[int(kind) - 1]
    save(fr.CONFIG, dump(cfg))
    fr.link("check.cpt")
    print("已保存", fr.CONFIG)


def register(target, entry):
    path = CLIENTS[target]
    toml = target == "codex"
    raw = path.read_text("utf-8-sig") if path.exists() else ("" if toml else "{}")
    doc = tomlkit.parse(raw) if toml else json.loads(raw)
    key = "mcp_servers" if toml else "mcpServers"
    if key not in doc:
        doc[key] = {}
    if KEY in doc[key]:
        if dict(doc[key][KEY]) != entry:
            raise ValueError("同名 MCP 配置冲突，原文件未修改。请手动合并 " + str(fr.HOME / "mcp.json"))
    else:
        doc[key][KEY] = entry
        save(path, tomlkit.dumps(doc) if toml else dump(doc))
    skill = Path("skills/finereport-agent/SKILL.md")
    save(path.parent / skill, (BASE / skill).read_text("utf-8-sig"))
    print("客户端配置", path, "Skill", path.parent / skill)


async def check(entry):
    async with stdio_client(StdioServerParameters(**entry)) as streams, ClientSession(*streams) as c:
        await c.initialize()
        names = [t.name for t in (await c.list_tools()).tools]
        if not {"fr_create_dashboard", "fr_preview_screenshot", "fr_validate_template"}.issubset(names):
            raise RuntimeError("请重新运行客户端对应的 setup.cmd 更新服务")
        print(len(names), "个工具", names)
        print(len((await c.list_resources()).resources), "个资源")
        result = await c.call_tool("fr_status", {})
        if result.isError:
            raise RuntimeError(result.content[0].text)
        print("本机状态", result.structuredContent or result.content[0].text)


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else "menu"
    if target == "menu":
        target = {"1": "codex", "2": "workbuddy", "3": "gemini", "4": "deepseek", "5": "export"}.get(
            input("1 Codex  2 WorkBuddy  3 Gemini CLI  4 DeepSeek 客户端  5 通用配置：").strip()
        )
    if target not in (*CLIENTS, "configure", "check", "deepseek", "export"):
        raise ValueError("未知客户端")
    if target == "configure" or not fr.CONFIG.exists():
        configure()
    dest = fr.HOME / "report.py"
    entry = {"command": sys.executable, "args": ["-X", "utf8", str(dest)]}
    if target not in ("check", "configure"):
        for filename in (
            "__init__.py",
            "audit.py",
            "catalog.py",
            "controls.py",
            "designer.py",
            "verify.py",
        ):
            module = BASE / "frstudio" / filename
            save(fr.HOME / "frstudio" / module.name, module.read_text("utf8"))
        save(dest, (BASE / "report.py").read_text("utf8"))
        for example in ("create.json", "dashboard.json", "server-dashboard.json", "verify.json"):
            save(fr.HOME / "examples" / example, (BASE / "examples" / example).read_text("utf-8-sig"))
        save(fr.HOME / "mcp.json", dump({"mcpServers": {KEY: entry}}))
        for cmd in ("preview-login.cmd", "preview-forget.cmd"):
            save(fr.HOME / cmd, (BASE / cmd).read_text("utf-8-sig"))
        skill = Path("skills/finereport-agent/SKILL.md")
        save(fr.HOME / skill, (BASE / skill).read_text("utf-8-sig"))
        if target in CLIENTS:
            register(target, entry)
        else:
            print("请在支持 stdio MCP 的本机客户端导入", fr.HOME / "mcp.json")
    if dest.is_file():
        asyncio.run(check(entry))
    print("配置完成。重启客户端，调用 fr_status 核对连接别名和可用图表。")


if __name__ == "__main__":
    main()
