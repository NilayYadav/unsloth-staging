import sys, time; sys.path.insert(0, "/data/pr20492"); from wd import WD
app, out, want = sys.argv[1], sys.argv[2], sys.argv[3]
w = WD(); w.start(app); time.sleep(20)
def cx(using, val):
    for el in reversed(w.finds(using, val)):
        try: w.click(el); return True
        except Exception: pass
    return False
print("settings", cx("css selector", "button[aria-label='Settings']")); time.sleep(3)
print("appearance", cx("xpath", "//*[(self::button or @role='tab' or self::a) and normalize-space(.)='Appearance']")); time.sleep(3)
x = f"//*[normalize-space(text())='GPU rendering']/ancestor::*[.//button[normalize-space(.)='{want}']][1]//button[normalize-space(.)='{want}']"
els = w.finds("xpath", x); print("found", len(els))
w.s("POST", f"/element/{list(els[0].values())[0]}/click", {}) if els else None
time.sleep(4); w.shot(out + f"/gpu_set_{want}.png")
print(w.js("return [...document.querySelectorAll('button')].filter(e=>e.offsetParent && /restart|relaunch/i.test(e.innerText)).map(e=>e.innerText)"))
w.quit()
