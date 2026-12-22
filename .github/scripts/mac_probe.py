"""Shipped macOS app: with Settings open, does dragging the window's top strip move the window or close Settings?"""
import json, os, subprocess, sys, time
from pathlib import Path
import Quartz as Q
from PIL import Image

OUT = Path(os.environ["OUT"]); OUT.mkdir(parents=True, exist_ok=True); APP = os.environ["APP_BIN"]
def win():
    best = None
    for w in Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID):
        if "unsloth" in str(w.get("kCGWindowOwnerName", "")).lower() and w.get("kCGWindowLayer") == 0:
            b = w["kCGWindowBounds"]; r = [int(b[k]) for k in ("X", "Y", "Width", "Height")]
            if not best or r[2] * r[3] > best[2] * best[3]: best = r
    return best
def ev(t, x, y): Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, t, (x, y), Q.kCGMouseButtonLeft)); time.sleep(.04)
def drag(x, y, dx, dy):
    ev(Q.kCGEventMouseMoved, x, y); ev(Q.kCGEventLeftMouseDown, x, y); time.sleep(.1)
    for i in range(1, 11): ev(Q.kCGEventLeftMouseDragged, x + dx * i / 10, y + dy * i / 10)
    ev(Q.kCGEventLeftMouseUp, x + dx, y + dy); time.sleep(1)
def key(code, flags=0):
    for d in (True, False):
        e = Q.CGEventCreateKeyboardEvent(None, code, d); Q.CGEventSetFlags(e, flags); Q.CGEventPost(Q.kCGHIDEventTap, e); time.sleep(.05)
    time.sleep(1)
def shot(n):
    f = OUT / f"{n}.png"; subprocess.run(["screencapture", "-x", str(f)]); im = Image.open(f).convert("L"); w = win()
    k = im.width / Q.CGDisplayBounds(Q.CGMainDisplayID()).size.width
    box = [int(v * k) for v in (w[0] + 20, w[1] + w[3] - 26, w[0] + 120, w[1] + w[3] - 12)]
    px = list(im.crop(box).getdata()); return round(sum(px) / len(px), 1)
p = subprocess.Popen([APP]); rows = {}
try:
    end = time.time() + 240
    while time.time() < end and not (win() and win()[2] > 800): time.sleep(1)
    time.sleep(12); subprocess.run(["open", "-a", str(Path(APP).parents[2])]); time.sleep(1); print("INFO window", win()); shot("0-start")
    key(53); key(53); w = win(); rows["edge_brightness_closed"] = shot("1-settings-closed")
    drag(w[0] + w[2] * .6, w[1] + 10, 40, 30); w2 = win(); rows["control_drag_moves_window_without_modal"] = w[:2] != w2[:2]
    key(43, Q.kCGEventFlagMaskCommand); rows["edge_brightness_settings_open"] = shot("2-settings-open")
    w = win(); drag(w[0] + w[2] * .6, w[1] + 10, 40, 30); w2 = win(); rows["window_moved_with_settings_open"] = w[:2] != w2[:2]
    rows["edge_brightness_after_drag"] = shot("3-after-drag")
    c, o, a = (rows[k] for k in ("edge_brightness_closed", "edge_brightness_settings_open", "edge_brightness_after_drag"))
    rows["settings_opened"] = abs(c - o) > 5; rows["settings_closed_by_drag"] = rows["settings_opened"] and abs(a - c) < abs(a - o)
except Exception as e: rows["void"] = f"{type(e).__name__}: {e}"
finally: p.kill()
print("ROW " + json.dumps(rows)); (OUT / "results.json").write_text(json.dumps(rows, indent=1))
if rows.get("settings_opened") and (rows.get("settings_closed_by_drag") or not rows.get("window_moved_with_settings_open")): print("STILL BROKEN"); sys.exit(1)
sys.exit(2 if "void" in rows or not rows.get("settings_opened") or not rows.get("control_drag_moves_window_without_modal") else 0)
