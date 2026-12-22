import os
import sys
from playwright.sync_api import sync_playwright
from scan_probe import Studio, emit, repo_dirs

base, head = repo_dirs()
W = os.path.expanduser("~/probe")
OUT = os.environ["SHOTS"]
PF = r"C:\Program Files\ProbeApp\models"
os.makedirs(OUT, exist_ok=True)


class Ui(Studio):
    """Same backend start as the API probe, but serving the built frontend."""

    api_only = False


def is_post(r):
    return r.request.method == "POST" and r.url.endswith("/api/hub/scan-folders")


def sign_in(pg, s, password):
    pg.goto(s.base)
    pg.wait_for_selector("#password", timeout=90000)
    pg.fill("#password", password)
    pg.keyboard.press("Enter")
    pg.wait_for_selector("#password", state="detached", timeout=60000)
    pg.wait_for_timeout(1500)


def open_folders(pg, s):
    pg.goto(s.base + "/hub?tab=downloaded")
    button = pg.locator('button[aria-label="Model folders"]').first
    button.wait_for(timeout=90000)
    pg.wait_for_timeout(1500)
    button.click()
    dlg = pg.get_by_role("dialog")
    dlg.wait_for()
    pg.wait_for_timeout(3000)
    return dlg


def state(pg, dlg):
    err = dlg.locator("#custom-folder-error")
    return {
        "error": err.inner_text() if err.count() else None,
        "toasts": [t.inner_text().replace("\n", " | ") for t in pg.locator("[data-sonner-toast]").all()],
        "rows": [" ".join(li.inner_text().split()) for li in dlg.locator("ul[aria-labelledby=custom-folders-heading] > li").all()],
        "switches": [x.get_attribute("data-state") for x in dlg.get_by_role("switch").all()],
    }


def add(pg, dlg, arm, path, shot):
    dlg.get_by_label("Folder path").fill(path)
    with pg.expect_response(is_post, timeout=60000) as resp:
        dlg.get_by_role("button", name="Add", exact=True).click()
    pg.wait_for_timeout(1800)
    pg.screenshot(path=f"{OUT}/{shot}.png")
    emit("ui-add", arm=arm, typed=path, status=resp.value.status, **state(pg, dlg))
    dlg.get_by_label("Folder path").fill("")


with sync_playwright() as p:
    b = p.chromium.launch()
    opts = {"viewport": {"width": 1280, "height": 860}, "device_scale_factor": 2}
    old = None
    for arm, repo, port in (("base", base, 9441), ("head", head, 9442)):
        s = Ui(arm, repo, f"{W}/ui-{arm}", port).start()
        pg = b.new_context(**opts).new_page()
        sign_in(pg, s, s.password)
        dlg = open_folders(pg, s)
        add(pg, dlg, arm, "/mnt/c/Windows/System32", f"{arm}-1-system32")
        add(pg, dlg, arm, PF, f"{arm}-2-program-files")
        add(pg, dlg, arm, r"C:\models", f"{arm}-3-normal-folder")
        s.stop()
        old = old or s

    u = Ui("head", head, old.home, 9443)
    u.password = old.password
    u.start()
    pg = b.new_context(**opts).new_page()
    sign_in(pg, u, u.password)
    dlg = open_folders(pg, u)
    pg.screenshot(path=f"{OUT}/update-1-opened.png")
    emit("ui-update", arm="head", note="PR on the merge base home", **state(pg, dlg))
    row = dlg.locator("ul[aria-labelledby=custom-folders-heading] > li").filter(has_text="Program Files")
    with pg.expect_response(is_post, timeout=60000) as resp:
        row.get_by_role("switch").click()
    pg.wait_for_timeout(1500)
    pg.screenshot(path=f"{OUT}/update-2-switch.png")
    emit("ui-update", arm="head", note="Sub-folders switch clicked", status=resp.value.status, **state(pg, dlg))
    pg.wait_for_timeout(6000)
    with pg.expect_response(lambda r: r.request.method == "DELETE" and "/scan-folders/" in r.url, timeout=60000) as resp:
        row.get_by_role("button", name="Remove models").click()
    pg.wait_for_timeout(1200)
    emit("ui-update", arm="head", note="removed", status=resp.value.status, **state(pg, dlg))
    with pg.expect_response(is_post, timeout=60000) as resp:
        pg.get_by_role("button", name="Undo").first.click()
    pg.wait_for_timeout(1500)
    pg.screenshot(path=f"{OUT}/update-3-undo.png")
    emit("ui-update", arm="head", note="Undo clicked", status=resp.value.status, **state(pg, dlg))
    u.stop()
    b.close()
print("PROBE_DONE", flush=True)
