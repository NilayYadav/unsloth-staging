"""Do popups, the title bar and the update screen behave while a modal is open? Browser + Tauri stub."""
import asyncio, base64, json, os, secrets, socket, struct, subprocess, sys, time, urllib.request, zlib
from pathlib import Path
from playwright.async_api import async_playwright

HOME = Path(os.environ["UNSLOTH_STUDIO_HOME"])
OUT = Path(os.environ["STUDIO_ARTIFACT_DIR"]); OUT.mkdir(parents=True, exist_ok=True)
BROWSER = os.environ.get("STUDIO_BROWSER", "chromium")
PW = "Repro-" + secrets.token_hex(12)
def png(w=320, h=200):
    c = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + c(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + c(b"IDAT", zlib.compress((b"\0" + b"\x30\x90\xd0" * w) * h)) + c(b"IEND", b"")
IMG = "data:image/png;base64," + base64.b64encode(png()).decode()
SETTINGS = '[role="dialog"][data-state="open"].settings-surface'
VIEWER = '[role="dialog"][data-state="open"]:has([aria-label="Zoom in"])'
ROWS = []

def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]

def http(base, path, body=None, token=None, method=None):
    h = {"Content-Type": "application/json"}
    if token: h["Authorization"] = "Bearer " + token
    r = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), h, method=method)
    return json.loads(urllib.request.urlopen(r, timeout=60).read() or b"{}")

def start():
    exe = next(p for p in (HOME / "bin/unsloth", HOME / "bin/unsloth.exe", HOME / "unsloth_studio/bin/unsloth",
                           HOME / "unsloth_studio/Scripts/unsloth.exe") if p.is_file())
    p = port(); base = f"http://127.0.0.1:{p}"
    log = open(OUT / "studio.log", "w")
    proc = subprocess.Popen([str(exe), "studio", "-H", "127.0.0.1", "-p", str(p)], stdout=log, stderr=log,
                            stdin=subprocess.DEVNULL, env=dict(os.environ, UNSLOTH_STUDIO_PASSWORD=PW))
    for _ in range(240):
        try:
            if http(base, "/api/health").get("status"): return proc, base, p
        except Exception: pass
        time.sleep(1)
    print(open(OUT / "studio.log").read()[-1500:]); sys.exit("VOID studio did not start")

APP = {"current_version": "2026.8.7", "latest_version": "2099.1.0", "update_available": True, "install_source": "pypi",
       "can_show_web_notification": True, "release_notes_url": "https://unsloth.ai", "checked_at": "2099-01-01T00:00:00Z"}
LLAMA = {"supported": True, "update_available": True, "llama_update_available": True, "update_component": "llama",
         "installed_tag": "b10333", "latest_tag": "b10400", "update_size_bytes": 28 << 20, "source_build": False,
         "component": "llama.cpp", "job": {"state": "idle", "message": ""}}

class T:
    def __init__(s, page, inv): s.p, s.inv = page, inv
    async def vis(s, sel):
        l = s.p.locator(sel); return bool(await l.count()) and await l.first.is_visible()
    async def mid(s, sel):
        last = None
        for _ in range(40):
            now = await s.p.locator(sel).first.bounding_box()
            if now and now == last: break
            last = now; await s.p.wait_for_timeout(200)
        b = await s.p.locator(sel).first.bounding_box()
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
    async def click(s, sel=None, xy=None):
        x, y = xy or await s.mid(sel)
        await s.p.mouse.move(x, y); await s.p.mouse.down(); await s.p.mouse.up(); await s.p.wait_for_timeout(700)
    async def top(s, x, y):
        return await s.p.evaluate("""([x,y]) => { const e = document.elementFromPoint(x,y); if (!e) return 'none'; if (e.hasAttribute('data-tauri-drag-region')) return 'drag-region';
          return e.closest('.settings-surface') ? 'settings' : e.closest('[data-slot$="-overlay"]') ? 'backdrop' : (e.innerText||e.tagName).slice(0,40) }""", [x, y])
    async def settings(s):
        gear = s.p.locator('[aria-label="Settings"]:visible').first; await gear.wait_for(timeout=30000)
        for _ in range(4):
            await gear.click()
            try: await s.p.wait_for_selector(SETTINGS, timeout=6000); break
            except Exception: pass
        await s.p.wait_for_selector(SETTINGS, timeout=1000); await s.p.wait_for_timeout(600)
    async def calls(s, name):
        return await s.p.evaluate("n => (window.__unsloth_scene?.invokes||[]).filter(c => c === n).length", name)

async def case(br, ctx_info, name, fn, desktop=False, path="/chat"):
    base, seed, stub = ctx_info
    c = await br.new_context(viewport={"width": 1280, "height": 800})
    if desktop: await c.add_init_script(stub)
    await c.add_init_script(seed)
    def js(o): return lambda r: asyncio.ensure_future(r.fulfill(status=200, content_type="application/json", body=json.dumps(o)))
    await c.route("**/api/studio/update-status*", js(APP)); await c.route("**/api/llama/update-status*", js(LLAMA))
    p = await c.new_page(); row = {"case": name}
    try:
        await p.goto(base + path, wait_until="domcontentloaded", timeout=90000)
        row.update(await fn(T(p, None)))
        await p.screenshot(path=str(OUT / f"{name}.png"))
    except Exception as e:
        row["void"] = f"{type(e).__name__}: {str(e).splitlines()[0][:220]}"
        try: await p.screenshot(path=str(OUT / f"VOID-{name}.png"))
        except Exception: pass
    await c.close(); ROWS.append(row); print("ROW " + json.dumps(row), flush=True)

WEBCARD = '[data-testid="web-update-banner"]'
SNOOZE = '[data-testid="web-update-snooze-button"]'
async def gone(t, sel):
    for i in range(30):
        if not await t.vis(sel): return True
        await t.p.wait_for_timeout(100)
    return False
async def control_settings_card(t):
    await t.p.wait_for_selector(WEBCARD, timeout=60000); await t.settings(); await t.click(SNOOZE); one = await gone(t, WEBCARD)
    r = {"popup_closed": one, "modal_still_open": await t.vis(SETTINGS)}
    if not one:
        await t.click(SNOOZE); r["closed_on_second_click"] = await gone(t, WEBCARD)
    return r
async def no_modal_card(t):
    await t.p.wait_for_selector(WEBCARD, timeout=60000); await t.p.wait_for_timeout(1500); await t.click(SNOOZE)
    return {"popup_closed": await gone(t, WEBCARD), "modal_still_open": True}
async def open_viewer(t):
    img = t.p.locator('img[data-streamdown="image"]').first
    await img.wait_for(state="visible", timeout=60000); await img.click()
    await t.p.wait_for_selector(VIEWER, timeout=20000); await t.p.wait_for_timeout(500)
async def viewer_card(t):
    await t.p.wait_for_selector(WEBCARD, timeout=60000); await open_viewer(t)
    await t.p.screenshot(path=str(OUT / "viewer_card-before.png")); await t.click(SNOOZE)
    return {"popup_closed": await gone(t, WEBCARD), "modal_still_open": await t.vis(VIEWER)}
async def viewer_toast(t):
    img = t.p.locator('img[data-streamdown="image"]').first; await img.wait_for(state="visible", timeout=60000)
    await t.p.evaluate("() => { const f = window.fetch; window.__f = f; window.fetch = (u, o) => String(u?.url ?? u).startsWith('data:') ? Promise.reject(new TypeError('blocked')) : f(u, o) }")
    await img.hover(); await t.p.locator('button[title="Download image"]').first.click()
    toast = '[data-sonner-toast]'; await t.p.wait_for_selector(toast, timeout=15000); await t.p.evaluate("window.fetch = window.__f")
    await open_viewer(t); await t.p.screenshot(path=str(OUT / "viewer_toast-before.png"))
    n = await t.p.locator(toast).count(); await t.click(toast + " [data-close-button]")
    return {"popup_closed": await t.p.locator(toast).count() < n, "modal_still_open": await t.vis(VIEWER)}

DRAG = '[data-slot="window-titlebar-drag"]'
def bar(sel, cmd):
    async def f(t):
        await t.p.wait_for_selector(DRAG, timeout=60000); await t.settings(); n = await t.calls(cmd); await t.click(sel)
        return {"control_worked": await t.calls(cmd) > n, "modal_still_open": await t.vis(SETTINGS)}
    return f
async def grip(t):
    await t.p.wait_for_selector(DRAG, timeout=60000); await t.settings(); n = await t.calls("plugin:window|start_resize_dragging")
    await t.click(xy=(640, 798))
    return {"control_worked": await t.calls("plugin:window|start_resize_dragging") > n, "modal_still_open": await t.vis(SETTINGS)}
async def typed(t):
    await t.p.wait_for_selector(DRAG, timeout=60000)
    btn = t.p.get_by_role("button", name="New task").first; await btn.wait_for(timeout=30000); await btn.click()
    box = t.p.locator('[role="dialog"] textarea').first; await box.wait_for(timeout=15000); await box.fill("a long prompt I just typed")
    await t.p.screenshot(path=str(OUT / "typed_prompt-before.png")); await t.click(DRAG)
    still = await t.vis('[role="dialog"] textarea'); left = await box.input_value() if still else None
    if not still:
        await btn.click(); await box.wait_for(timeout=15000); left = await box.input_value()
    return {"modal_still_open": still, "text_after": left}
async def mac_strip(t):
    await t.p.wait_for_selector("[data-tauri-drag-region]", state="attached", timeout=60000); await t.settings()
    top = await t.top(640, 12); await t.click(xy=(640, 12))
    return {"top_element_on_strip": top, "modal_still_open": await t.vis(SETTINGS)}
def update(mode):
    async def f(t):
        await t.p.evaluate("m => { window.__updateMode = m }", mode)
        await t.p.wait_for_selector('[data-testid="tauri-update-banner"]', timeout=60000); await t.settings()
        b = t.p.locator(SETTINGS).get_by_role("button", name="Update now").first
        await b.wait_for(timeout=20000); await b.click(); await t.p.wait_for_timeout(1500)
        r = {"modal_still_open": await t.vis(SETTINGS), "start_calls": await t.calls("start_backend_update"), "centre_shows": await t.top(640, 400), "update_screen_mounted": await t.p.evaluate("/Updating|Update failed/.test(document.body.innerText)")}
        if mode == "fail":
            retry = t.p.get_by_role("button", name="Retry", exact=True, include_hidden=True).last; await retry.wait_for(state="attached", timeout=15000)
            x, y = (lambda q: (q["x"] + q["width"] / 2, q["y"] + q["height"] / 2))(await retry.bounding_box())
            r["on_top_of_retry"] = await t.top(x, y); await t.p.screenshot(path=str(OUT / "update_fail-before.png"))
            await t.click(xy=(x, y)) if r["on_top_of_retry"] != "settings" else await t.click(xy=(20, 400))
            r["retry_ran_on_first_click"] = await t.calls("start_backend_update") > r["start_calls"]
            r["settings_after_first_click"] = await t.vis(SETTINGS)
        return r
    return f

async def main():
    proc, base, p = start()
    try:
        s = http(base, "/api/auth/login", {"username": "unsloth", "password": PW}); tok = s["access_token"]
        now = int(time.time() * 1000)
        http(base, "/api/chat/threads", {"id": "repro-1", "title": "Repro", "modelType": "base", "createdAt": now}, tok)
        http(base, "/api/chat/threads/repro-1/messages/u1", {"id": "u1", "threadId": "repro-1", "role": "user", "content": [{"type": "text", "text": "show me"}], "createdAt": now}, tok, "PUT")
        http(base, "/api/chat/threads/repro-1/messages/a1", {"id": "a1", "threadId": "repro-1", "parentId": "u1", "role": "assistant", "content": [{"type": "text", "text": f"Here it is\n\n![repro]({IMG})"}], "createdAt": now + 1}, tok, "PUT")
        seed = "window.__unslothE2EWebUpdateDelayMs=150;" + "".join(f"localStorage.setItem({json.dumps(k)},{json.dumps(v)});" for k, v in
               (("unsloth_auth_token", tok), ("unsloth_auth_refresh_token", s.get("refresh_token", ""))))
        stub = (Path(__file__).parent / "modal_tauri_stub.js").read_text(encoding="utf-8")
        for k, v in (("__PORT__", str(p)), ("__ACCESS__", tok), ("__REFRESH__", s.get("refresh_token", ""))): stub = stub.replace(k, v)
        info = (base, seed, stub); chat = "/chat?thread=repro-1"
        jobs = [("control_popup_no_modal", no_modal_card, False, "/chat"), ("control_settings_popup", control_settings_card, False, "/chat"), ("viewer_card", viewer_card, False, chat),
                ("viewer_toast", viewer_toast, False, chat), ("update_running", update("hang"), True, "/chat"), ("update_failed", update("fail"), True, "/chat")]
        if sys.platform == "darwin": jobs += [("mac_drag_strip", mac_strip, True, "/chat")]
        else: jobs += [("control_resize_grip", grip, True, "/chat"), ("titlebar_drag", bar(DRAG, "plugin:window|start_dragging"), True, "/chat"),
                       ("titlebar_minimize", bar('[aria-label="Minimize window"]', "plugin:window|minimize"), True, "/chat"),
                       ("titlebar_maximize", bar('[aria-label="Maximize window"]', "plugin:window|toggle_maximize"), True, "/chat"), ("typed_prompt", typed, True, "/tasks")]
        async with async_playwright() as pw:
            br = await getattr(pw, BROWSER).launch(); sem = asyncio.Semaphore(3)
            async def one(n, f, d, path):
                async with sem: await case(br, info, n, f, d, path)
            await asyncio.gather(*(one(*j) for j in jobs)); await br.close()
    finally: proc.terminate()
    (OUT / "results.json").write_text(json.dumps(ROWS, indent=1))
    void = [r["case"] for r in ROWS if "void" in r]; bad = [r["case"] for r in ROWS if r["case"].startswith("control") and not r.get("modal_still_open")]
    broken = [r["case"] for r in ROWS if "void" not in r and not r["case"].startswith(("control", "update")) and not r.get("modal_still_open")]
    broken += [r["case"] for r in ROWS if r["case"].startswith("update") and "void" not in r and (r["modal_still_open"] or not r["update_screen_mounted"])]
    broken += [r["case"] for r in ROWS if r.get("popup_closed") is False or r.get("control_worked") is False or r.get("retry_ran_on_first_click") is False or r.get("top_element_on_strip", "drag-region") != "drag-region"]
    print("SUMMARY " + json.dumps({"void": void, "controls_failed": bad, "still_broken": broken}))
    sys.exit(2 if void or bad else 1 if broken else 0)
asyncio.run(main())
