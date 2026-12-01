"""Drive the exact PR build with a real Studio service, GGUF and browser page."""
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "source"
HOME = Path.home() / ".unsloth" / "studio"
PRIVATE = ROOT / "private-runtime"
OUT = ROOT / "evidence"
MODEL = PRIVATE / "Qwen3-0.6B-Q4_K_M.gguf"
MODEL_SHA256 = "ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a"
MODEL_REV = "50968a4468ef4233ed78cd7c3de230dd1d61a56b"
HEAD = "c11a95a3adfad2532713f3b55fff23067d48ecdb"
PROMPT = "What is the capital of France? Answer in one sentence."
FOLLOWUP = "Write 12 practical tips for caring for a basil plant indoors. Give each tip one sentence."
CDP = 9222


def download():
    PRIVATE.mkdir(exist_ok=True)
    url = f"https://huggingface.co/unsloth/Qwen3-0.6B-GGUF/resolve/{MODEL_REV}/{MODEL.name}?download=true"
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers={"User-Agent": "Studio-GGUF-CI/1.0"}), timeout=90) as data, MODEL.open("wb") as file:
                shutil.copyfileobj(data, file, length=1 << 20)
            with MODEL.open("rb") as file:
                assert hashlib.file_digest(file, "sha256").hexdigest() == MODEL_SHA256
            print(f"Verified public GGUF ({MODEL.stat().st_size} bytes)")
            return
        except Exception as exc:
            print("GGUF download attempt", attempt + 1, type(exc).__name__, getattr(exc, "code", ""))
            if attempt == 2:
                raise RuntimeError("Could not download and validate the public GGUF") from None
            time.sleep(4)


def configure_desktop():
    source = json.loads((SOURCE / "studio/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
    windows = source["app"]["windows"]
    main, = [window for window in windows if window["label"] == "main"]
    main["additionalBrowserArgs"] = (
        "--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection "
        f"--remote-debugging-port={CDP}"
    )
    (ROOT / "desktop-probe.json").write_text(json.dumps({"app": {"windows": windows}}), encoding="utf-8")


def request(base, path, *, payload=None, token=None, timeout=30):
    headers = {}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode()
    try:
        with urlopen(Request(base + path, data=data, headers=headers), timeout=timeout) as response:
            return json.load(response)
    except HTTPError as exc:
        raise RuntimeError(f"{path} returned HTTP {exc.code}") from None


def wait_for(label, fn, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            value = fn()
            if value:
                return value
        except (OSError, ValueError, RuntimeError):
            pass
        time.sleep(1)
    raise RuntimeError(f"Timed out waiting for {label}")


def login(base):
    bootstrap = HOME / "auth" / ".bootstrap_password"
    password_file = PRIVATE / "test-password"
    if bootstrap.exists():
        password = bootstrap.read_text(encoding="utf-8").strip()
        token = request(base, "/api/auth/login", payload={"username": "unsloth", "password": password})
        new_password = "StudioCI@" + secrets.token_urlsafe(22)
        rotated = request(base, "/api/auth/change-password", token=token["access_token"],
                          payload={"current_password": password, "new_password": new_password})
        password_file.write_text(new_password, encoding="utf-8")
        if "access_token" in rotated:
            return rotated
    return request(base, "/api/auth/login",
                   payload={"username": "unsloth", "password": password_file.read_text(encoding="utf-8")})


def open_panel(page, expect):
    page.locator("[data-chat-header-actions]").get_by_role("button", name="New tab", exact=True).click()
    panel = page.get_by_role("region", name="Browser", exact=True)
    expect(panel).to_be_visible(timeout=12000)
    return panel


def settled(page, expect):
    expect(page.locator('[data-artifact-layout-animating="true"]')).to_have_count(0)
    expect(page.locator('[data-artifact-surface-visible="true"]')).to_be_visible()


def scene(page, expect, base, token, mode):
    page.set_default_timeout(12000)
    streams = []
    history_requests = []

    def record_response(response):
        path = urlparse(response.url).path
        if response.request.method == "POST" and ("/chat-runs/" in path or path == "/v1/chat/completions"):
            streams.append((path, response.status))
        if path.startswith(("/api/chat/threads", "/api/auth/status")):
            history_requests.append([path, response.status])

    page.on("response", record_response)
    project = page.get_by_role("button", name="New project", exact=True).first
    expect(project).to_be_visible(timeout=30000)
    project.focus()
    page.keyboard.press("Enter")
    dialog = page.get_by_role("dialog")
    name = f"Live project browser {mode}"
    dialog.get_by_label("Project name", exact=True).fill(name)
    dialog.get_by_role("button", name="Create project", exact=True).click()
    expect(page.get_by_role("heading", name=name, exact=True)).to_be_visible(timeout=25000)

    panel = open_panel(page, expect)
    modal = page.get_by_role("dialog", name="Browser", exact=True)
    expect(modal).to_be_visible()
    expect(panel.get_by_role("button", name="Enter full view", exact=True)).to_have_count(0)
    panel.get_by_role("button", name="Close browser", exact=True).click()
    expect(modal).to_have_count(0)
    composer = page.get_by_role("textbox", name="Message input")
    composer.fill(PROMPT)
    composer.press("Enter")
    assistant = page.locator('[data-role="assistant"]')
    answer = assistant.get_by_text(re.compile(r"^(The capital of France is Paris|Paris is the capital of France)\.?$")).last
    expect(answer).to_be_visible(timeout=100000)
    stop = page.get_by_role("button", name="Stop generating", exact=True)
    expect(stop).to_have_count(0, timeout=90000)
    project_query = parse_qs(urlparse(page.url).query)
    project_id, = project_query["project"]
    assert "thread" not in project_query, "The first conversation already switched to its saved thread route"
    panel = open_panel(page, expect)
    expect(modal).to_have_count(0)
    settled(page, expect)
    docked = panel.bounding_box()
    reply = answer.bounding_box()
    assert reply["x"] + reply["width"] <= docked["x"] + 1, "The browser covers the reply"
    print(f"PASS {mode}: project reply visible beside the {docked['width']:.0f}px dock")

    address = panel.get_by_role("textbox", name="Search or enter a URL")
    address.fill("https://example.com/")
    address.press("Enter")
    tab = panel.get_by_role("tab", selected=True)
    expect(tab).to_contain_text("Example Domain", timeout=25000)
    tab_id = tab.get_attribute("data-tab-id")
    seen_url = re.compile(r"^(https://)?example\.com/?$")
    expect(address).to_have_value(seen_url)
    later = page.get_by_role("button", name="Later", exact=True)
    if later.is_visible():
        later.click()
    page.mouse.move(25, 30)
    page.screenshot(path=OUT / f"{mode}-docked.png")

    panel.get_by_role("button", name="Enter full view", exact=True).click()
    expect(page.locator("[data-browser-full-view]")).to_be_visible()
    page.wait_for_function("""w => document.querySelector('[data-slot="browser-panel"]').getBoundingClientRect().width > w + 100""", arg=docked["width"])
    full_width = panel.bounding_box()["width"]
    panel.get_by_role("button", name="Exit full view", exact=True).click()
    settled(page, expect)
    panel.get_by_role("button", name="Floating window", exact=True).click()
    expect(page.locator("[data-browser-floating]")).to_be_visible()
    panel.get_by_role("button", name="Dock to side", exact=True).click()
    settled(page, expect)
    expect(tab).to_have_attribute("data-tab-id", tab_id)
    handle = page.locator(".chat-artifact-split [role=separator]")
    handle.focus()
    for _ in range(3):
        page.keyboard.press("ArrowLeft")
    resized_width = panel.bounding_box()["width"]
    assert resized_width > docked["width"] + 15, "The dock did not resize"
    print(f"PASS {mode}: full view {full_width:.0f}px, float/redock, resize {resized_width:.0f}px")

    composer.fill(FOLLOWUP)
    composer.press("Enter")
    expect(stop).to_be_visible(timeout=25000)
    expect(panel).to_be_visible()
    expect(answer).to_be_visible()
    expect(tab).to_have_attribute("data-tab-id", tab_id)
    expect(modal).to_have_count(0)
    expect(stop).to_have_count(0, timeout=125000)
    expect(assistant).to_have_count(2)
    expect(address).to_have_value(seen_url)

    threads = request(base, f"/api/chat/threads?project_id={project_id}", token=token)["threads"]
    thread, = threads
    history = request(base, f"/api/chat/threads/{thread['id']}/messages", token=token)["messages"]
    replies = [
        "".join(part.get("text", "") for part in item["content"] if part.get("type") == "text")
        for item in history if item["role"] == "assistant"
    ]
    assert len(replies) == 2 and "Paris" in replies[0] and len(replies[1]) > 50
    assert sum(status == 200 for _, status in streams) >= 2, streams
    row = page.get_by_test_id("recent-thread").and_(page.locator('[data-thread-id="' + thread["id"] + '"]'))
    row.click()
    expect(page).to_have_url(re.compile(r"[?&]thread="))
    expect(tab).to_have_attribute("data-tab-id", tab_id)
    reload_facts = {"saved_turns": len(replies), "before_reload_url": page.url}
    try:
        expect(answer).to_be_visible(timeout=30000)
        reload_facts["reply_visible_on_saved_route"] = True
        history_requests.clear()
        page.reload(wait_until="domcontentloaded")
        expect(answer).to_be_visible(timeout=30000)
        reload_facts["reply_visible_after_reload"] = True
    finally:
        reload_facts["observed_url"] = page.url
        reload_facts["visible_assistant_nodes"] = assistant.count()
        reload_facts["history_requests"] = history_requests
        reloaded_history = request(base, f"/api/chat/threads/{thread['id']}/messages", token=token)["messages"]
        reload_facts["saved_assistant_messages_after_reload"] = sum(item["role"] == "assistant" for item in reloaded_history)
        (OUT / f"{mode}-reload-facts.json").write_text(json.dumps(reload_facts, indent=2), encoding="utf-8")
    if not panel.count():
        panel = open_panel(page, expect)
    settled(page, expect)
    assert abs(panel.bounding_box()["width"] - resized_width) < 4
    print(f"PASS {mode}: real follow-up finished with page docked, tab retained on reopen, width retained after reload")
    return {
        "head": HEAD, "runner": os.environ.get("RUNNER_OS"), "mode": mode,
        "model": MODEL.stem, "first_answer": replies[0], "saved_turns": len(replies),
        "initial_dock_width": docked["width"], "full_view_width": full_width,
        "resized_width": resized_width, "tab_retained_on_reopen": True,
        "studio_inference_statuses": [status for _, status in streams],
    }


def drive(mode):
    from playwright.sync_api import expect, sync_playwright

    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=SOURCE, text=True).strip()
    assert head == HEAD == os.environ["PR_HEAD"]
    OUT.mkdir(exist_ok=True)
    windows = os.name == "nt"
    if mode == "desktop":
        command = [str(SOURCE / "studio/src-tauri/target/debug/unsloth-studio.exe")]
        port = 8888
    else:
        shim = HOME / "bin" / ("unsloth.exe" if windows else "unsloth")
        if not shim.exists():
            fallback = shutil.which("unsloth")
            if not fallback:
                raise RuntimeError("Installed Studio launcher is absent")
            shim = Path(fallback)
        port = 19825
        command = [str(shim), "studio", "-H", "127.0.0.1", "-p", str(port),
                   "--frontend", str(SOURCE / "studio/frontend/dist")]
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ, UNSLOTH_DESKTOP_PORT=str(port), HF_HUB_OFFLINE="1",
               WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-port={CDP}")
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(command, cwd=SOURCE, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=not windows)
        try:
            health = wait_for("live Studio API", lambda: request(base, "/api/health", timeout=3), 140)
            assert health.get("status") == "healthy"
            wait_for("Studio's bootstrap credential", lambda: (HOME / "auth/.bootstrap_password").exists()
                     or (PRIVATE / "test-password").exists(), 45)
            tokens = login(base)
            token = tokens["access_token"]
            request(base, "/api/inference/load", token=token, timeout=120,
                    payload={"model_path": str(MODEL), "max_seq_length": 4096})
            status = request(base, "/api/inference/status", token=token)
            assert status.get("is_gguf") and status.get("active_model") == MODEL.stem
            print(f"Studio ready and real GGUF loaded ({mode}, {os.environ.get('RUNNER_OS')})")
            init = ("if (self === top) for (const [key, value] of Object.entries(" +
                    json.dumps(dict(unsloth_auth_token=token, unsloth_refresh_token=tokens.get("refresh_token", ""))) +
                    ")) localStorage.setItem(key, value)")
            with sync_playwright() as playwright:
                if mode == "desktop":
                    cdp = f"http://127.0.0.1:{CDP}"
                    wait_for("Studio WebView2 debugger", lambda: request(cdp, "/json/version", timeout=2), 45)
                    browser = playwright.chromium.connect_over_cdp(cdp)
                    page = next(page for context in browser.contexts for page in context.pages
                                if "tauri.localhost" in page.url or page.url.startswith("tauri://"))
                    assert page.evaluate("Boolean(window.__TAURI_INTERNALS__)"), "Expected the actual native app"
                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.evaluate("() => {" + init + "}")
                    page.reload(wait_until="domcontentloaded")
                    page.wait_for_function("location.pathname.startsWith('/chat')", timeout=30000)
                else:
                    browser = playwright.chromium.launch()
                    context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US")
                    context.add_init_script(init)
                    page = context.new_page()
                    page.goto(base + "/chat", wait_until="domcontentloaded")
                try:
                    facts = scene(page, expect, base, token, mode)
                    (OUT / f"{mode}-facts.json").write_text(json.dumps(facts, indent=2), encoding="utf-8")
                except Exception:
                    if "/chat" in page.url:
                        page.screenshot(path=OUT / f"{mode}-failure.png", timeout=7000)
                    raise
                finally:
                    browser.close()
        except Exception:
            print(f"Studio child exit status: {process.poll()}")
            raise
        finally:
            if windows:
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            elif process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=12)
            except subprocess.TimeoutExpired:
                process.kill()


if __name__ == "__main__":
    mode, = sys.argv[1:]
    if mode == "download":
        download()
    elif mode == "desktop-config":
        configure_desktop()
    else:
        assert mode in ("desktop", "web")
        drive(mode)
