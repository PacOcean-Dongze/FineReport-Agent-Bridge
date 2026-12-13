"""Local-only render checks. No access to the user's normal browser profile."""

import asyncio
import json
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from pydantic import Field

import report as fr

from .audit import fr_validate_template, widgets
from .controls import Strict


class Scenario(Strict):
    params: dict[str, str] = Field(
        default_factory=dict, description="Parameter control names and serialized actual values"
    )
    expected: dict[str, str | float | int] = Field(
        min_length=1,
        max_length=40,
        description="First-page cell addresses and independent expected values, e.g. A3",
    )


def origin():
    u = urlsplit(fr.link("check.cpt"))
    return u.scheme + "://" + u.netloc


def state_path():
    return fr.HOME / "preview-session.bin"


def store_session(cookies):
    import win32crypt

    if not cookies:
        raise ValueError("No local login cookies")
    payload = json.dumps({"origin": origin(), "cookies": cookies}).encode()
    blob = win32crypt.CryptProtectData(payload, "FineReport preview", None, None, None, 1)
    state_path().write_bytes(blob)


def read_session():
    if not state_path().is_file():
        return []
    import pywintypes
    import win32crypt

    try:
        raw = win32crypt.CryptUnprotectData(state_path().read_bytes(), None, None, None, 1)[1]
        obj = json.loads(raw)
        if obj.get("origin") == origin():
            return obj["cookies"]
    except (pywintypes.error, OSError, ValueError, KeyError, TypeError):
        return []
    return []


def preview_url(viewlet, params):
    path = fr.inside(viewlet)
    doc = fr.parse(path)
    known = {
        name.lower()
        for name, w in widgets(doc)
        if w.get("class", "").endswith(
            (".TextEditor", ".ComboBox", ".ComboCheckBox", ".DateEditor", ".NumberEditor")
        )
    }
    if len(params) > 12:
        raise ValueError("Too many parameters")
    for k, v in params.items():
        if (
            k.lower() not in known
            or not re.fullmatch(r"[A-Za-z_]\w{0,47}", k)
            or k.lower()
            in {"op", "reportlet", "viewlet", "format", "sessionid", "formlet", "token", "redirect"}
            or k.lower().startswith("fine_")
        ):
            raise ValueError("Use a parameter control name from fr_inspect_template")
        # Accept simple codes, dates and lists. No SQL syntax from a URL.
        if len(v) > 400 or not re.fullmatch(r"[\w., -]*|'[\w. -]+'(?:,'[\w. -]+')*", v) or "--" in v:
            raise ValueError("Use plain values or a list of quoted codes")
    url = fr.link(path.relative_to(fr.root()).as_posix())
    return url + ("&" + urlencode(params) if params else "")


def compare(cells, expected, tolerance=0):
    if not expected or len(expected) > 40 or not 0 <= tolerance <= 100000:
        raise ValueError("Supply 1 to 40 expected cells and a nonnegative absolute tolerance")
    checks = {}
    for raw_key, want in expected.items():
        k = raw_key.upper()
        if not re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,5}", k) or k in checks:
            raise ValueError("Use unique cell addresses like A3")
        got = cells.get(k)
        match = False
        if got is not None and str(got).strip():
            gs, ws = str(got).strip(), str(want).strip()

            def number(x):
                if not re.fullmatch(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", x):
                    raise InvalidOperation
                return Decimal(x.replace(",", ""))

            try:
                match = abs(number(gs) - number(ws)) <= Decimal(str(tolerance))
            except InvalidOperation:
                match = gs == ws
        checks[k] = {"actual": got, "expected": want, "match": match}
    return {"matched": all(x["match"] for x in checks.values()), "checks": checks}


def diagnose(status, location, text):
    if (
        status in (401, 403)
        or "/login" in location.lower()
        or "decision/login" in text.lower()
        or re.search(r"(?<!\d)11300001(?!\d)", text)
    ):
        return "LOGIN_OR_PERMISSION"
    if re.search(r"(?<!\d)31300013(?!\d)", text) or "找不到数据连接" in text:
        return "JDBC_ALIAS_NOT_FOUND"
    if status >= 400:
        return "HTTP_ERROR"
    if status >= 300:
        return "REDIRECT"
    if re.search(r"错误代码[:：]\s*\d+|数据集执行错误|SQLException", text, re.IGNORECASE):
        return "REPORT_ERROR"
    return "REACHABLE"


def fr_diagnose_errors(viewlet: str) -> dict:
    """Check structure, uncredentialed HTTP, common connection and login errors. Never read global logs."""
    import urllib.error
    import urllib.request as req

    result = fr_validate_template(viewlet)
    if not result["passed"]:
        return dict(result, status="STATIC_ERROR")

    class NoRedirect(req.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    try:
        try:
            resp = req.build_opener(req.ProxyHandler({}), NoRedirect).open(
                preview_url(viewlet, {}), timeout=6
            )
        except urllib.error.HTTPError as exc:
            resp = exc
        with resp:
            body = resp.read(120000).decode("utf8", "ignore")
            status = diagnose(resp.status, resp.headers.get("Location", ""), body)
            return dict(
                result,
                status=status,
                http=resp.status,
                saved_session=bool(read_session()),
                authenticated_check=False,
            )
    except OSError:
        return dict(result, status="OFFLINE")


async def browser_start(playwright, visible=False):
    from playwright.async_api import Error

    try:
        return await playwright.chromium.launch(channel="msedge", headless=not visible)
    except Error:
        return await playwright.chromium.launch(headless=not visible)


async def login():
    """Run manually from preview-login.cmd. The MCP never opens this prompt."""
    from playwright.async_api import async_playwright

    url = fr.settings()["preview"]
    site = origin()
    if not url.rstrip("/").endswith("/view/report"):
        raise ValueError("Unexpected preview path")
    async with async_playwright() as pw:
        browser = await browser_start(pw, visible=True)
        try:
            context = await browser.new_context()
            page = await context.new_page()
            await page.goto(
                url.rstrip("/")[: -len("/view/report")] + "/login", wait_until="domcontentloaded"
            )
            await asyncio.to_thread(
                input, "在独立浏览器中完成帆软登录，返回此窗口按回车保存本机登录会话。"
            )
            if not page.url.startswith(site + "/") or "/login" in urlsplit(page.url).path.lower():
                raise ValueError("尚未完成本地登录")
            cookies = await context.cookies([url])
            store_session(cookies)
            print("已加密保存本机预览会话。会话过期后请重新登录。")
        finally:
            await browser.close()


async def local_route(route):
    req = route.request
    if req.url.startswith(origin() + "/") and req.method in ("GET", "POST", "OPTIONS", "HEAD"):
        await route.continue_()
    else:
        await route.abort()


# FineReport's paginated HTML uses A3-0-<page id> etc. Only read visible first-page cells.
READ_CELLS = r"""() => {
 const out = {};
 for (const el of document.querySelectorAll("td[id], [role='cell'][id], [role='gridcell'][id]")) {
   const match = /^([A-Z]{1,3}[1-9]\d{0,5})(?:-\d+)*$/.exec(el.id);
   if (!match || !el.getClientRects().length) continue;
   const value = el.innerText.trim();
   if (value && !out[match[1]]) out[match[1]] = value.slice(0, 320);
   if (Object.keys(out).length >= 1500) break;
 }
 return out;
}"""


async def render(viewlet, params, screenshot, expected=None, tolerance=0):
    url = preview_url(viewlet, params)
    result = {"viewlet": viewlet, "render_verified": False, "data_verified": False}
    try:
        from playwright.async_api import Error, TimeoutError, async_playwright
    except ImportError:
        return dict(result, status="INSTALL_PREVIEW", hint="Run preview-setup.cmd")
    try:
        async with async_playwright() as pw:
            browser = await browser_start(pw)
            try:
                context = await browser.new_context(
                    viewport={"width": 1440, "height": 1100},
                    service_workers="block",
                    accept_downloads=False,
                )
                await context.route("**/*", local_route)
                if hasattr(context, "route_web_socket"):
                    await context.route_web_socket("**/*", lambda ws: ws.close())
                cookies = read_session()
                if cookies:
                    await context.add_cookies(cookies)
                page = await context.new_page()
                response = await page.goto(url, wait_until="domcontentloaded", timeout=15000)
                status = response.status if response else 0
                result["http"] = status
                previous = None
                cells = {}
                for _ in range(25):
                    await asyncio.sleep(0.4)
                    if not page.url.startswith(origin() + "/"):
                        return dict(result, status="UNEXPECTED_ORIGIN")
                    body = await page.locator("body").inner_text(timeout=3000)
                    code = diagnose(status, urlsplit(page.url).path, body[:5000])
                    if code != "REACHABLE":
                        return dict(result, status=code)
                    if await page.locator("input[type=password]:visible").count():
                        return dict(result, status="LOGIN_OR_PERMISSION")
                    cells = await page.evaluate(READ_CELLS)
                    if (
                        cells
                        and previous == cells
                        and (not expected or all(k.upper() in cells for k in expected))
                    ):
                        break
                    previous = cells
                if not cells:
                    return dict(result, status="NO_VISIBLE_CELLS")
                result.update(status="RENDERED", visible_cells=len(cells), render_verified=True)
                if expected:
                    check = compare(cells, expected, tolerance)
                    result.update(check, data_verified=check["matched"])
                if screenshot:
                    # The FineReport viewer scrolls a nested panel. Expand just the isolated
                    # browser to include the first report page, with a memory bound.
                    bottom = await page.evaluate("""() => Math.max(0,...Array.from(
                        document.querySelectorAll("td[id]")).slice(0,3000).map(
                        c=>c.getBoundingClientRect().bottom))""")
                    if bottom > 1060:
                        await page.set_viewport_size(
                            {"width": 1440, "height": min(5400, int(bottom) + 38)}
                        )
                        result["height_limited"] = bottom > 5362
                    await asyncio.sleep(1.2)
                    folder = fr.HOME / "screenshots"
                    folder.mkdir(exist_ok=True)
                    path = folder / (uuid4().hex + ".png")
                    await page.screenshot(path=str(path), full_page=True, timeout=10000)
                    result["screenshot"] = str(path)
                return result
            finally:
                await browser.close()
    except TimeoutError:
        return dict(result, status="TIMEOUT")
    except Error as exc:
        reason = (
            "BROWSER_UNAVAILABLE" if "executable" in str(exc).lower() else "BROWSER_OR_NETWORK_ERROR"
        )
        return dict(result, status=reason)
    except OSError:
        return dict(result, status="LOCAL_IO_ERROR")


async def fr_preview_screenshot(viewlet: str, params: dict[str, str] | None = None) -> dict:
    """Headlessly render a trusted local report. Save a PNG under the local profile only after visible cells load."""
    return await render(viewlet, params or {}, True)


async def fr_compare_data(
    viewlet: str,
    expected: dict[str, str | int | float],
    params: dict[str, str] | None = None,
    tolerance: float = 0,
) -> dict:
    """Compare visible first-page cells to independent values supplied from a database query. No database access by this tool."""
    compare({}, expected, tolerance)
    return await render(viewlet, params or {}, False, expected, tolerance)


async def fr_test_filters(viewlet: str, cases: list[Scenario], tolerance: float = 0) -> dict:
    """Run 1–4 independent URL parameter cases with expected cells. Does not simulate mouse input."""
    if not 1 <= len(cases) <= 4:
        raise ValueError("Supply 1 to 4 cases")
    results = []
    for case in cases:
        result = await fr_compare_data(viewlet, case.expected, case.params, tolerance)
        results.append(result)
        if result["status"] in ("INSTALL_PREVIEW", "LOGIN_OR_PERMISSION", "BROWSER_UNAVAILABLE"):
            break
    return {
        "passed": len(results) == len(cases) and all(r["data_verified"] for r in results),
        "cases": results,
        "total": len(cases),
    }


def register(app):
    for fn in (fr_diagnose_errors, fr_preview_screenshot, fr_compare_data, fr_test_filters):
        app.tool()(fn)
