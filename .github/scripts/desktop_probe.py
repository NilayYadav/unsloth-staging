"""Drive the shipped Desktop app with the real OS mouse while a modal is open (Linux: WebDriver, Windows: WebView2 CDP)."""
import base64, json, os, struct, subprocess, sys, time, urllib.request, zlib
from pathlib import Path

OUT = Path(os.environ["OUT"]); OUT.mkdir(parents=True, exist_ok=True)
APP = os.environ["APP_BIN"]; WIN = sys.platform == "win32"; ROWS = []
def png(w=320, h=200):
    c = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + c(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + c(b"IDAT", zlib.compress((b"\0" + b"\x30\x90\xd0" * w) * h)) + c(b"IEND", b"")
IMG = "data:image/png;base64," + base64.b64encode(png()).decode()

def wait(fn, t, every=0.3):
    end = time.time() + t; last = None
    while time.time() < end:
        try:
            last = fn()
            if last: return last
        except Exception as e: last = e
        time.sleep(every)
    raise TimeoutError(f"{t}s, last={str(last)[:160]}")

class Cdp:
    def __init__(s, url):
        import websocket
        s.n = 0; s.ws = websocket.create_connection(url, timeout=60, suppress_origin=True)
        for m, a in (("Page.enable", {}), ("Page.addScriptToEvaluateOnNewDocument", {"source": "Object.defineProperty(Navigator.prototype, 'webdriver', {get: () => true}); localStorage.unsloth_onboarding_done = 'true';"})): s.send(m, a)
        first = s.ev("location.href"); wait(s.ready, 120); print("INFO first page", first, flush=True)
    def ready(s): return s.ev("location.href.includes(" + json.dumps(os.environ.get("PAGE", "tauri")) + ") && document.readyState === 'complete'")
    def send(s, method, params): s.n += 1; s.ws.send(json.dumps({"id": s.n, "method": method, "params": params}))
    def ev(s, code):
        s.send("Runtime.evaluate", {"expression": code, "returnByValue": True, "awaitPromise": True, "userGesture": True})
        while True:
            m = json.loads(s.ws.recv())
            if m.get("id") == s.n: break
        r = m.get("result", {})
        if "error" in m or "exceptionDetails" in r: raise RuntimeError(json.dumps(m)[:300])
        return r["result"].get("value")
    def js(s, body, *a): return s.ev("(function () { " + body + " }).apply(null, " + json.dumps(a) + ")")
    def ajs(s, body): return s.ev("(async () => { " + body + " })()")
def tauri_page():
    t = json.loads(urllib.request.urlopen("http://127.0.0.1:9222/json/list", timeout=5).read())
    return next((x for x in t if x.get("type") == "page" and os.environ.get("PAGE", "tauri") in x["url"] and x.get("webSocketDebuggerUrl")), None)

if WIN:
    import ctypes
    from ctypes import wintypes
    from PIL import ImageGrab
    u = ctypes.windll.user32; u.SetProcessDPIAware()
    class D:
        def __init__(s):
            env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=9222")
            s.proc = subprocess.Popen([APP], env=env)
            try: s.cdp = Cdp(wait(tauri_page, 180)["webSocketDebuggerUrl"])
            except Exception: s.shot("VOID-attach"); s.quit(); raise
            s.js, s.ajs = s.cdp.js, s.cdp.ajs; print("INFO attached", s.js("return location.href"), flush=True)
        def hwnd(s):
            r = []
            def cb(h, _):
                n = ctypes.create_unicode_buffer(200); u.GetWindowTextW(h, n, 200)
                if u.IsWindowVisible(h) and n.value == "Unsloth": r.append(h)
                return True
            u.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(cb), 0); return r[0] if r else None
        def titles(s):
            r = []
            def cb(h, _):
                n = ctypes.create_unicode_buffer(200); u.GetWindowTextW(h, n, 200)
                if n.value: r.append([n.value[:40], bool(u.IsWindowVisible(h))])
                return True
            u.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(cb), 0); return r[:25]
        def pos(s):
            q = wintypes.RECT(); u.GetWindowRect(s.hwnd(), ctypes.byref(q)); return [q.left, q.top, q.right - q.left, q.bottom - q.top]
        def front(s):
            try: h = wait(s.hwnd, 90)
            except TimeoutError: print("INFO windows", s.titles(), flush=True); raise
            u.ShowWindow(h, 9)
            if not getattr(s, "placed", 0):
                time.sleep(3); s.placed = 1; sw = u.GetSystemMetrics(0); u.SetWindowPos(h, wintypes.HWND(-1), 10, 10, min(1000, sw - 20), 680, 0x40); time.sleep(1)
                x, y, w, _ = s.pos(); u.SetWindowPos(h, wintypes.HWND(-1), min(10, sw - w), 10, 0, 0, 0x41); print("INFO placed", s.pos(), "screen", sw, u.GetSystemMetrics(1))
            u.SetForegroundWindow(h)
        def minimized(s): return bool(u.IsIconic(s.hwnd()))
        def esc(s): u.keybd_event(0x1B, 0, 0, 0); u.keybd_event(0x1B, 0, 2, 0)
        def move(s, x, y): u.SetCursorPos(int(x), int(y))
        def down(s): u.mouse_event(2, 0, 0, 0, 0)
        def up(s): u.mouse_event(4, 0, 0, 0, 0)
        def shot(s, n):
            try: ImageGrab.grab().save(OUT / f"{n}.png")
            except Exception as e: print("shot", e)
        def dim(s):
            x, y, w, h = s.pos(); px = list(ImageGrab.grab((x + w // 3, y + h - 9, x + w // 2, y + h - 4)).convert("L").getdata()); return round(sum(px) / len(px), 1)
        def keys(s, *k):
            for c in k: u.keybd_event(c, 0, 0, 0)
            for c in reversed(k): u.keybd_event(c, 0, 2, 0)
            time.sleep(1.2)
        def pixels(s):
            s.front(); time.sleep(1); s.shot("pixels-start"); base = s.dim(); rows = {"case": "pixels", "closed": base}
            for name, dx, drag in (("drag", .5, True), ("minimize", None, False)):
                s.keys(0x11, 0xBC); s.shot(f"pixels-{name}-before"); o = s.dim(); x, y, w, h = s.pos()
                s.move(x + w * dx if dx else x + w - 115, y + 17); time.sleep(.2); s.down(); time.sleep(.1)
                if drag:
                    for i in range(1, 7): s.move(x + w * dx + 10 * i, y + 17 + 6 * i); time.sleep(.05)
                s.up(); time.sleep(1); m = s.minimized(); s.front(); time.sleep(1); s.shot(f"pixels-{name}-after"); a = s.dim()
                rows[name] = {"settings_open": o, "after": a, "window_moved": s.pos()[:2] != [x, y], "minimized": m}; s.keys(0x1B)
            print("ROW " + json.dumps(rows), flush=True)
        def quit(s): subprocess.run(["taskkill", "/F", "/T", "/PID", str(s.proc.pid)], capture_output=True)
else:
    class D:
        def __init__(s):
            s.drv = subprocess.Popen(["tauri-driver", "--port", "4444"], stdout=open(OUT / "driver.log", "w"), stderr=subprocess.STDOUT)
            wait(lambda: s.r("GET", "/status") is not None, 30)
            s.sid = s.r("POST", "/session", {"capabilities": {"alwaysMatch": {"tauri:options": {"application": APP}}}}, 120)["sessionId"]
        def r(s, m, p, b=None, t=60):
            q = urllib.request.Request("http://127.0.0.1:4444" + p, None if b is None else json.dumps(b).encode(), {"Content-Type": "application/json"}, method=m)
            return json.loads(urllib.request.urlopen(q, timeout=t).read()).get("value")
        def js(s, body, *a): return s.r("POST", f"/session/{s.sid}/execute/sync", {"script": body, "args": list(a)})
        def ajs(s, body): return s.r("POST", f"/session/{s.sid}/execute/async", {"script": "const done = arguments[0]; (async () => { " + body + " })().then(done, e => done('ERR ' + e));", "args": []})
        def x(s, *a): return subprocess.run(["xdotool", *map(str, a)], capture_output=True, text=True).stdout.strip()
        def wid(s):
            best = (0, None)
            for w in s.x("search", "--name", "Unsloth").split():
                g = dict(l.split("=") for l in s.x("getwindowgeometry", "--shell", w).splitlines() if "=" in l)
                a = int(g.get("WIDTH", 0)) * int(g.get("HEIGHT", 0))
                if a > best[0]: best = (a, w)
            return best[1]
        def pos(s):
            g = dict(l.split("=") for l in s.x("getwindowgeometry", "--shell", s.wid()).splitlines() if "=" in l)
            return [int(g[k]) for k in ("X", "Y", "WIDTH", "HEIGHT")]
        def front(s): s.x("windowmap", s.wid()); s.x("windowactivate", "--sync", s.wid())
        def minimized(s): return "Iconic" in subprocess.run(["xprop", "-id", s.wid(), "WM_STATE"], capture_output=True, text=True).stdout
        def esc(s): s.x("key", "Escape")
        def move(s, x, y): s.x("mousemove", int(x), int(y))
        def down(s): s.x("mousedown", 1)
        def up(s): s.x("mouseup", 1)
        def shot(s, n): subprocess.run(["import", "-window", "root", str(OUT / f"{n}.png")], capture_output=True)
        def quit(s): s.drv.terminate(); subprocess.run(["pkill", "-f", APP], capture_output=True)

OPEN = "return [...document.querySelectorAll('[role=dialog][data-state=open]')]"
settings = lambda d: d.js(OPEN + ".some(e => e.classList.contains('settings-surface'))")
viewer = lambda d: d.js(OPEN + ".some(e => e.querySelector('[aria-label=\"Zoom in\"]'))")
has = lambda d, sel: d.js("return !!document.querySelector(arguments[0])", sel)
def go(d, path): d.js("history.pushState({}, '', arguments[0]); dispatchEvent(new PopStateEvent('popstate'));", path)
def mid(d, sel, text=None):
    return d.js("""const e = [...document.querySelectorAll(arguments[0])].find(e => e.getBoundingClientRect().width > 0 && (!arguments[1] || (e.innerText||'').trim() === arguments[1]));
      if (!e) return null; const r = e.getBoundingClientRect(); return [r.left + r.width/2, r.top + r.height/2];""", sel, text)

def main():
    d = D(); CAL = {}
    def cal():
        d.js("window.__m = null; window.addEventListener('mousemove', e => { window.__m = [e.clientX, e.clientY] }, true)")
        x, y, w, h = d.pos(); pts = []
        for fx, fy in ((.4, .4), (.6, .6)):
            n = (int(x + w * fx), int(y + h * fy)); d.move(n[0] - 3, n[1]); time.sleep(.15); d.js("window.__m = null"); d.move(*n)
            c = wait(lambda: d.js("return window.__m"), 5); pts.append((n, c))
        (a, b), (e, f) = pts; k = (e[0] - a[0]) / (f[0] - b[0]); CAL.update(k=k, ox=a[0] - b[0] * k - x, oy=a[1] - b[1] * k - y)
    def nat(c):
        x, y, *_ = d.pos(); return x + CAL["ox"] + c[0] * CAL["k"], y + CAL["oy"] + c[1] * CAL["k"]
    def click(c, drag=None):
        x, y = nat(c); d.move(x - 2, y); d.move(x, y); time.sleep(.15); d.down(); time.sleep(.1)
        if drag:
            for i in range(1, 7): d.move(x + drag[0] * i / 6, y + drag[1] * i / 6); time.sleep(.05)
        d.up(); time.sleep(.8)
    def one():
        n = d.js(OPEN + ".length")
        if n > 1: raise RuntimeError(f"{n} dialogs open, expected 1")
    def opened():
        for _ in range(4):
            if settings(d): break
            g = wait(lambda: mid(d, '[aria-label="Settings"]'), 10)
            if g[0] > 0: click(g)
            else: d.js("[...document.querySelectorAll('[aria-label=\"Settings\"]')].find(e => e.getBoundingClientRect().width > 0).click()")
            try: wait(lambda: settings(d), 4)
            except TimeoutError: pass
        wait(lambda: settings(d), 1); time.sleep(.5); one()
    def closed():
        for _ in range(5):
            if d.js(OPEN + ".length === 0"): return
            d.esc(); time.sleep(.7)
        wait(lambda: d.js(OPEN + ".length === 0"), 3)
    def case(name, fn):
        row = {"case": name}
        try: row.update(fn()); one()
        except Exception as e: row["void"] = f"{type(e).__name__}: {str(e)[:220]}"
        d.shot(("VOID-" if "void" in row else "") + name); ROWS.append(row); print("ROW " + json.dumps(row), flush=True)

    try:
        wait(lambda: d.js("return location.pathname.startsWith('/chat') && !!document.querySelector('[data-slot=\"window-titlebar-drag\"]')"), 240)
        PRESS = "const b = [...document.querySelectorAll('button')].find(b => b.innerText.trim() === arguments[0]); b?.click(); return !!b"
        def loaded():
            if mid(d, '[aria-label="Settings"]'): return True
            if d.js(PRESS, "Retry"): print("INFO pressed Retry", flush=True); time.sleep(5)
        d.front(); wait(loaded, 200, 1); end = time.time() + 20
        while time.time() < end:
            if d.js(PRESS, "Skip setup"): print("INFO closed the welcome window", flush=True); time.sleep(2); break
            time.sleep(1)
        n = d.js(OPEN + ".length"); print("INFO dialogs at start", n, "webdriver", d.js("return navigator.webdriver"), flush=True); d.shot("loaded")
        if n: raise RuntimeError(f"{n} dialogs open before the test")
        d.js("document.querySelector('[data-onboarding]') && dispatchEvent(new Event('noop'))")
        print("INFO " + json.dumps({"ua": d.js("return navigator.userAgent"), "path": d.js("return location.pathname"), "window": d.pos()}))
        if has(d, "[data-onboarding]"):
            d.js("document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}))"); time.sleep(1)
        cal(); print("INFO " + json.dumps(CAL)); DRAG = '[data-slot="window-titlebar-drag"]'; CARD = '[data-testid="tauri-update-banner"]'

        def free_drag():
            a = d.pos(); click(mid(d, DRAG), drag=(50, 30)); b = d.pos(); return {"window_moved": a[:2] != b[:2], "modal_still_open": True}
        case("control_drag_no_modal", free_drag)

        def popup_control():
            wait(lambda: has(d, CARD), 60); opened(); n = "[data-testid=tauri-update-release-notes-toggle]"
            click(mid(d, n)); r = d.js("return document.querySelector(arguments[0]).getAttribute('aria-expanded') === 'true'", n); click(mid(d, n)); return {"popup_reacted": r, "modal_still_open": settings(d)}
        if 0: case("control_popup_over_settings", popup_control)

        def drag():
            opened(); d.shot("titlebar_drag-before"); a = d.pos(); click(mid(d, DRAG), drag=(-70, 50)); b = d.pos()
            return {"window_moved": a[:2] != b[:2], "modal_still_open": settings(d)}
        case("titlebar_drag", drag)

        def mini():
            opened(); click(mid(d, '[aria-label="Minimize window"]')); m = d.minimized(); d.front(); time.sleep(.8); return {"window_minimized": m, "modal_still_open": settings(d)}
        case("titlebar_minimize", mini)

        def maxi():
            opened(); a = d.pos(); click(mid(d, '[aria-label="Maximize window"]')); b = d.pos(); r = {"window_maximized": b[2] > a[2], "modal_still_open": settings(d)}
            time.sleep(.5); click(wait(lambda: mid(d, '[aria-label="Restore window"]'), 5)); return r
        case("titlebar_maximize", maxi)

        def typed():
            closed(); go(d, "/tasks"); wait(lambda: mid(d, "button", "New task"), 20); click(mid(d, "button", "New task")); T = '[role=dialog] textarea'; wait(lambda: has(d, T), 10); time.sleep(.4)
            d.js("""const t = document.querySelector(arguments[0]); Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(t, 'a long prompt I just typed'); t.dispatchEvent(new Event('input', {bubbles: true}));""", T)
            time.sleep(.3); d.shot("typed_prompt-before"); click(mid(d, DRAG), drag=(40, 20)); still = has(d, T)
            if not still: click(mid(d, "button", "New task")); wait(lambda: has(d, T), 10)
            v = d.js("return document.querySelector(arguments[0]).value", T); d.shot("typed_prompt-reopened"); closed(); go(d, "/chat"); return {"modal_still_open": still, "text_after": v}
        case("typed_prompt", typed)

        def view():
            closed()
            now = int(time.time() * 1000); md = f"Here it is\n\n![cat]({IMG})"
            r = d.ajs(f"""const h = {{'Content-Type': 'application/json', Authorization: 'Bearer ' + localStorage.getItem('unsloth_auth_token')}}; const b = 'http://127.0.0.1:' + {json.dumps(os.environ.get('STUDIO_PORT', '8888'))};
              const p = async (m, u, o) => (await fetch(b + u, {{method: m, headers: h, body: JSON.stringify(o)}})).status;
              return [await p('POST', '/api/chat/threads', {{id: 'repro-1', title: 'Repro', modelType: 'base', createdAt: {now}}}),
               await p('PUT', '/api/chat/threads/repro-1/messages/u1', {{id: 'u1', threadId: 'repro-1', role: 'user', content: [{{type: 'text', text: 'show me'}}], createdAt: {now}}}),
               await p('PUT', '/api/chat/threads/repro-1/messages/a1', {{id: 'a1', threadId: 'repro-1', parentId: 'u1', role: 'assistant', content: [{{type: 'text', text: {json.dumps(md)}}}], createdAt: {now + 1}}})];""")
            go(d, "/chat?thread=repro-1"); I = 'img[data-streamdown="image"]'; wait(lambda: d.js("const i = document.querySelector(arguments[0]); return !!i && i.complete && i.naturalWidth > 0", I), 40)
            d.js("document.querySelector(arguments[0]).scrollIntoView({block: 'center'})", I); time.sleep(.8); click(mid(d, I)); wait(lambda: viewer(d), 10); time.sleep(.5); d.shot("viewer_popup-before")
            click(mid(d, '[aria-label="Minimize window"]')); m = d.minimized(); d.front(); time.sleep(.8); return {"seed": r, "window_minimized": m, "modal_still_open": viewer(d)}
        case("viewer_minimize", view)
        closed(); go(d, "/chat"); time.sleep(1)

        def grip():
            d.placed = 0; d.front(); time.sleep(1); opened(); w = d.js("return [innerWidth/2, innerHeight-2]"); click(w); d.move(5, 5); d.down(); d.up(); time.sleep(.5); return {"modal_still_open": settings(d)}
        case("control_resize_grip", grip)

        def upd():
            go(d, "/chat"); time.sleep(.5)
            if has(d, CARD): click(mid(d, CARD + " button.absolute"))
            opened(); wait(lambda: mid(d, ".settings-surface button", "Update now"), 20); d.shot("update_from_settings-before")
            click(mid(d, ".settings-surface button", "Update now")); time.sleep(1.5)
            under = d.js("return document.body.innerText.match(/Updating[^\\n]*/)?.[0] || null")
            top = d.js("const e = document.elementFromPoint(innerWidth/2, innerHeight/2); return e?.closest('.settings-surface') ? 'settings' : (e?.innerText || e?.tagName || '').slice(0, 60)")
            return {"update_screen_text": under, "modal_still_open": settings(d), "centre_shows": top}
        if 0: case("update_from_settings", upd)
    except Exception as e:
        d.shot("VOID-startup"); ROWS.append({"case": "startup", "void": str(e)[:300]}); print("VOID startup " + str(e)[:300])
    finally:
        (OUT / "results.json").write_text(json.dumps(ROWS, indent=1)); d.quit()
    void = [r["case"] for r in ROWS if "void" in r]; bad = [r["case"] for r in ROWS if r["case"].startswith("control") and not r.get("modal_still_open")]
    print("SUMMARY " + json.dumps({"void": void, "controls_failed": bad})); broken = [r["case"] for r in ROWS if "void" not in r and (not r["modal_still_open"] or False in (r.get("window_moved"), r.get("window_minimized"), r.get("window_maximized")))]; print("STILL_BROKEN " + json.dumps(broken)); return 2 if void or bad or len(ROWS) < 7 else 1 if broken else 0
if __name__ == "__main__":
    try: code = main()
    except Exception:
        import traceback; traceback.print_exc(); code = 2
    sys.exit(code)
