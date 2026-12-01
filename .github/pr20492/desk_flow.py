import sys, time, json, os
sys.path.insert(0, "/data/pr20492"); from wd import WD
app, out, prompt = sys.argv[1], sys.argv[2], open(sys.argv[3]).read().strip()
model = os.environ.get("MODEL_LABEL", "Qwen3.5-4B")
os.makedirs(out, exist_ok=True)
w = WD(); w.start(app)
log = []; T0 = time.time()
def wait_js(expr, timeout=300, every=1.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            v = w.js(expr)
            if v: return v
        except Exception: pass
        time.sleep(every)
    raise TimeoutError(expr)
def click_x(using, value, timeout=120, first=False):
    end = time.time() + timeout
    while True:
        try:
            els = w.finds(using, value)
            for el in (els if first else reversed(els)):
                try: w.click(el); return
                except Exception: pass
        except Exception: pass
        if time.time() > end: raise TimeoutError(value)
        time.sleep(1)
def byText(t, tag="*"):
    return f"[...document.querySelectorAll('{tag}')].reverse().find(e => e.offsetParent && e.textContent.trim() === {json.dumps(t)})"
INSTR = """
if (!window.__fc) { window.__fc = 0; window.__gaps = 0; window.__gapms = 0; window.__last = 0;
 (function loop(){ requestAnimationFrame(t => { window.__fc++; if (window.__last && t - window.__last > 50) { window.__gaps++; window.__gapms += t - window.__last; } window.__last = t; loop(); }); })(); }
return 1"""
def snap(tag):
    s = time.time()
    try: d = w.js("return {now: performance.now(), fc: window.__fc, gaps: window.__gaps, gapms: window.__gapms, rows: Math.max(0, ...[...document.querySelectorAll('.font-mono')].map(e => e.innerText.split('\\n').length)), cls: document.documentElement.className}", timeout=600)
    except Exception as e: d = {"err": str(e)[:100]}
    d["ping_ms"] = round((time.time() - s) * 1000); d["tag"] = tag; d["t"] = round(time.time() - T0, 2)
    log.append(d); print(json.dumps(d), flush=True)
wait_js("return location.href.includes('/chat') && document.body.innerText.includes('Select model') || document.body.innerText.includes(" + json.dumps(model) + ")", 300)
time.sleep(3)
w.shot(f"{out}/00_launch.png")
if os.environ.get("LOAD_VIA_API") == "1":
    import urllib.request
    sec = open(os.path.expanduser("~/.unsloth/studio/auth/.desktop_secret")).read().strip()
    def post(path, body, tok=None):
        h = {"Content-Type": "application/json"}
        if tok: h["Authorization"] = "Bearer " + tok
        r = urllib.request.Request("http://127.0.0.1:8888" + path, data=json.dumps(body).encode(), headers=h, method="POST")
        return json.loads(urllib.request.urlopen(r, timeout=1800).read())
    tok = post("/api/auth/desktop-login", {"secret": sec})["access_token"]
    post("/api/inference/load", {"model_path": os.environ.get("MODEL_REPO", "unsloth/Qwen3.5-4B-GGUF"), "gguf_variant": "Q4_K_M", "max_seq_length": 32768}, tok)
    print("loaded via api", flush=True)
else:
    click_x("xpath", "//button[contains(normalize-space(.), 'Select model')]")
    time.sleep(3)
    end = time.time() + 600
    while time.time() < end:
        try:
            si = w.find("css selector", "input[placeholder^='Search on device']"); w.type(si, model); break
        except Exception: time.sleep(2)
    time.sleep(3)
    wait_js("return !/Loading models/.test(document.body.innerText)", 900, 2)
    time.sleep(3); w.shot(f"{out}/01_picker.png")
    w.s("POST", "/actions", {"actions": [{"type": "pointer", "id": "m", "parameters": {"pointerType": "mouse"}, "actions": [{"type": "pointerMove", "x": 709, "y": 336, "origin": "viewport"}, {"type": "pointerDown", "button": 0}, {"type": "pointerUp", "button": 0}]}]})
    time.sleep(15); w.shot(f"{out}/01c_hub.png")
    click_x("xpath", f"//*[@role='option' and starts-with(normalize-space(.), '{model}')]", 300, first=True)
    time.sleep(8); w.shot(f"{out}/01d_variants.png")
    click_x("xpath", "//*[(@role='option' or self::button) and starts-with(normalize-space(.), 'Q4_K_M')]", 420, first=True)
time.sleep(5)
wait_js("return !!document.querySelector('[aria-label^=\"Model: " + model + "\"]') && !/Starting model|Loading model|Loading cached/.test(document.body.innerText)", 1200, 3)
w.s("POST", "/actions", {"actions": [{"type": "key", "id": "kb", "actions": [{"type": "keyDown", "value": "\ue00c"}, {"type": "keyUp", "value": "\ue00c"}]}]})
time.sleep(3)
w.shot(f"{out}/02_loaded.png")
time.sleep(10)
wait_js("return !/Starting model|Loading model|Loading cached/.test(document.body.innerText)", 1200, 3)
if not w.js("const e = document.querySelector('input[aria-label=Temperature]'); return !!(e && e.offsetParent && e.getBoundingClientRect().width > 0 && e.getBoundingClientRect().right <= innerWidth)"):
    click_x("css selector", "[aria-label='Open run settings']")
time.sleep(2)
for label, val in (("Temperature", "0"), ("Seed", "1")):
    el = w.find("css selector", f"input[aria-label='{label}']")
    w.s("POST", f"/element/{list(el.values())[0]}/clear", {}); w.type(el, val + "")
time.sleep(1); w.shot(f"{out}/03_settings.png")
click_x("css selector", "[aria-label='Close run settings']"); time.sleep(2)
w.js(INSTR)
box = w.find("css selector", "textarea[placeholder='Ask anything'], [aria-label='Message input']")
w.type(box, prompt); time.sleep(1); w.type(box, "")
snap("sent")
wait_js("return document.body.innerText.match(/Using tool|Python:/)", 900, 1)
time.sleep(2)
click_x("css selector", "[data-slot=tool-fallback-trigger]")
snap("tool_started")
idle = 0; i = 0
while time.time() - T0 < 3600:
    time.sleep(3); i += 1; snap(f"s{i}")
    if i % 10 == 0: w.shot(f"{out}/stream_{i:03d}.png")
    try: busy = w.js("return !!document.querySelector('[aria-label=\"Stop generating\"]')", timeout=600)
    except Exception: busy = True
    idle = idle + 1 if not busy else 0
    if idle >= 2: break
snap("stream_end"); w.shot(f"{out}/end.png")
for k in range(10): time.sleep(3); snap(f"after{k}")
lat = []
for k in range(4):
    before = w.js("return document.querySelector('[data-slot=tool-fallback-trigger]').getAttribute('aria-expanded')")
    s = time.time(); w.click(w.find("css selector", "[data-slot=tool-fallback-trigger]"))
    wait_js(f"return document.querySelector('[data-slot=tool-fallback-trigger]').getAttribute('aria-expanded') !== {json.dumps(before)}", 600, 0.05)
    lat.append(round((time.time() - s) * 1000)); time.sleep(1)
w.shot(f"{out}/final.png")
txt = w.js("return document.querySelector('main') ? document.querySelector('main').innerText : document.body.innerText")
open(f"{out}/end_text.txt", "w").write(txt)
json.dump({"log": log, "toggle_ms": lat}, open(f"{out}/result.json", "w"), indent=1)
print("DONE toggle", lat)
w.quit()
