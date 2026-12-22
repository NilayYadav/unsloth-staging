"""Drive the shipped Desktop app with the real OS mouse while a modal is open (Linux: WebDriver, Windows: WebView2 CDP)."""
import base64, json, os, subprocess, sys, time, urllib.request
from pathlib import Path

OUT = Path(os.environ["OUT"]); OUT.mkdir(parents=True, exist_ok=True)
APP = os.environ["APP_BIN"]; WIN = sys.platform == "win32"; ROWS = []
IMG = "https://huggingface.co/datasets/huggingface/documentation-images/resolve/main/pipeline-cat-chonk.jpeg"

def wait(fn, t, every=0.3):
    end = time.time() + t; last = None
    while time.time() < end:
        try:
            last = fn()
            if last: return last
        except Exception as e: last = e
        time.sleep(every)
    raise TimeoutError(f"{t}s, last={str(last)[:160]}")

if WIN:
    import ctypes
    from ctypes import wintypes
    from PIL import ImageGrab
    from playwright.sync_api import sync_playwright
    u = ctypes.windll.user32; u.SetProcessDPIAware()
    class D:
        def __init__(s):
            env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=9222")
            s.proc = subprocess.Popen([APP], env=env); s.pw = sync_playwright().start()
            s.b = wait(lambda: s.pw.chromium.connect_over_cdp("http://127.0.0.1:9222"), 90)
            s.page = wait(lambda: next(p for c in s.b.contexts for p in c.pages if "tauri" in p.url), 60)
        def js(s, body, *a): return s.page.evaluate("a => { const arguments_ = a; " + body.replace("arguments[", "arguments_[") + " }", list(a))
        def ajs(s, body): return s.page.evaluate("async () => { " + body + " }")
        def hwnd(s):
            r = []
            def cb(h, _):
                n = ctypes.create_unicode_buffer(200); u.GetWindowTextW(h, n, 200)
                if u.IsWindowVisible(h) and n.value == "Unsloth": r.append(h)
                return True
            u.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(cb), 0); return r[0]
        def pos(s):
            q = wintypes.RECT(); u.GetWindowRect(s.hwnd(), ctypes.byref(q)); return [q.left, q.top, q.right - q.left, q.bottom - q.top]
        def front(s): u.ShowWindow(s.hwnd(), 9); u.SetForegroundWindow(s.hwnd())
        def minimized(s): return bool(u.IsIconic(s.hwnd()))
        def move(s, x, y): u.SetCursorPos(int(x), int(y))
        def down(s): u.mouse_event(2, 0, 0, 0, 0)
        def up(s): u.mouse_event(4, 0, 0, 0, 0)
        def shot(s, n):
            try: ImageGrab.grab().save(OUT / f"{n}.png")
            except Exception as e: print("shot", e)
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
    return d.js("""const e = [...document.querySelectorAll(arguments[0])].find(e => !arguments[1] || (e.innerText||'').trim() === arguments[1]);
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
    def opened():
        if not settings(d): go(d, "/settings"); wait(lambda: settings(d), 20); time.sleep(.5)
    def case(name, fn):
        row = {"case": name}
        try: row.update(fn())
        except Exception as e: row["void"] = f"{type(e).__name__}: {str(e)[:220]}"
        d.shot(("VOID-" if "void" in row else "") + name); ROWS.append(row); print("ROW " + json.dumps(row), flush=True)

    try:
        wait(lambda: d.js("return location.pathname.startsWith('/chat') && !!document.querySelector('[data-slot=\"window-titlebar-drag\"]')"), 240)
        d.front(); time.sleep(1); d.js("document.querySelector('[data-onboarding]') && dispatchEvent(new Event('noop'))")
        print("INFO " + json.dumps({"ua": d.js("return navigator.userAgent"), "path": d.js("return location.pathname"), "window": d.pos()}))
        if has(d, "[data-onboarding]"):
            d.js("document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}))"); time.sleep(1)
        cal(); print("INFO " + json.dumps(CAL)); DRAG = '[data-slot="window-titlebar-drag"]'; CARD = '[data-testid="tauri-update-banner"]'

        def popup_control():
            wait(lambda: has(d, CARD), 60); opened(); n = "[data-testid=tauri-update-release-notes-toggle]"
            click(mid(d, n)); return {"popup_reacted": d.js("return document.querySelector(arguments[0]).getAttribute('aria-expanded') === 'true'", n), "modal_still_open": settings(d)}
        case("control_popup_over_settings", popup_control)

        def grip():
            opened(); w = d.js("return [innerWidth/2, innerHeight-2]"); click(w); return {"modal_still_open": settings(d)}
        case("control_resize_grip", grip)

        def drag():
            opened(); d.shot("titlebar_drag-before"); a = d.pos(); click(mid(d, DRAG), drag=(-70, 50)); b = d.pos()
            return {"window_moved": a[:2] != b[:2], "modal_still_open": settings(d)}
        case("titlebar_drag", drag)

        def mini():
            opened(); click(mid(d, '[aria-label="Minimize window"]')); m = d.minimized(); d.front(); time.sleep(.8); return {"window_minimized": m, "modal_still_open": settings(d)}
        case("titlebar_minimize", mini)

        def typed():
            go(d, "/tasks"); wait(lambda: mid(d, "button", "New task"), 20); click(mid(d, "button", "New task")); T = '[role=dialog] textarea'; wait(lambda: has(d, T), 10); time.sleep(.4)
            d.js("""const t = document.querySelector(arguments[0]); Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(t, 'a long prompt I just typed'); t.dispatchEvent(new Event('input', {bubbles: true}));""", T)
            time.sleep(.3); d.shot("typed_prompt-before"); click(mid(d, DRAG), drag=(40, 20)); still = has(d, T)
            if not still: click(mid(d, "button", "New task")); wait(lambda: has(d, T), 10)
            v = d.js("return document.querySelector(arguments[0]).value", T); d.shot("typed_prompt-reopened"); go(d, "/chat"); return {"modal_still_open": still, "text_after": v}
        case("typed_prompt", typed)

        def view():
            now = int(time.time() * 1000); md = f"Here it is\n\n![cat]({IMG})"
            r = d.ajs(f"""const h = {{'Content-Type': 'application/json', Authorization: 'Bearer ' + localStorage.getItem('unsloth_auth_token')}}; const b = 'http://127.0.0.1:' + {json.dumps(os.environ.get('STUDIO_PORT', '8888'))};
              const p = async (m, u, o) => (await fetch(b + u, {{method: m, headers: h, body: JSON.stringify(o)}})).status;
              return [await p('POST', '/api/chat/threads', {{id: 'repro-1', title: 'Repro', modelType: 'base', createdAt: {now}}}),
               await p('PUT', '/api/chat/threads/repro-1/messages/u1', {{id: 'u1', threadId: 'repro-1', role: 'user', content: [{{type: 'text', text: 'show me'}}], createdAt: {now}}}),
               await p('PUT', '/api/chat/threads/repro-1/messages/a1', {{id: 'a1', threadId: 'repro-1', parentId: 'u1', role: 'assistant', content: [{{type: 'text', text: {json.dumps(md)}}}], createdAt: {now + 1}}})];""")
            go(d, "/chat?thread=repro-1"); I = 'img[data-streamdown="image"]'; wait(lambda: d.js("const i = document.querySelector(arguments[0]); return !!i && i.complete && i.naturalWidth > 0", I), 40)
            d.js("document.querySelector(arguments[0]).scrollIntoView({block: 'center'})", I); time.sleep(.8); click(mid(d, I)); wait(lambda: viewer(d), 10); time.sleep(.5); d.shot("viewer_popup-before")
            click(mid(d, CARD + " button.absolute")); return {"seed": r, "popup_closed": not has(d, CARD), "modal_still_open": viewer(d)}
        case("viewer_popup", view)

        def upd():
            go(d, "/chat"); time.sleep(.5); opened(); wait(lambda: mid(d, ".settings-surface button", "Update now"), 20); d.shot("update_from_settings-before")
            click(mid(d, ".settings-surface button", "Update now")); time.sleep(1.5)
            under = d.js("return document.body.innerText.match(/Updating[^\\n]*/)?.[0] || null")
            top = d.js("const e = document.elementFromPoint(innerWidth/2, innerHeight/2); return e?.closest('.settings-surface') ? 'settings' : (e?.innerText || e?.tagName || '').slice(0, 60)")
            return {"update_screen_text": under, "modal_still_open": settings(d), "centre_shows": top}
        case("update_from_settings", upd)
    except Exception as e:
        d.shot("VOID-startup"); ROWS.append({"case": "startup", "void": str(e)[:300]}); print("VOID startup " + str(e)[:300])
    finally:
        (OUT / "results.json").write_text(json.dumps(ROWS, indent=1)); d.quit()
    void = [r["case"] for r in ROWS if "void" in r]; bad = [r["case"] for r in ROWS if r["case"].startswith("control") and not r.get("modal_still_open")]
    print("SUMMARY " + json.dumps({"void": void, "controls_failed": bad})); return 2 if void or bad else 0
sys.exit(main())
