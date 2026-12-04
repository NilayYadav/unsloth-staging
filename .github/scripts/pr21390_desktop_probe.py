#!/usr/bin/env python3
# PR 21390: real Unsloth Desktop window (Tauri + WebView2) on Windows, driven over CDP with real clicks.
# Never prints or stores passwords, tokens or keys.
from __future__ import annotations

import argparse
import http.server
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import psutil
from playwright.sync_api import sync_playwright


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


CDP_PORT = _free_port()
CDP = f"http://127.0.0.1:{CDP_PORT}"
O1 = "http://localhost:3000"
O2 = "http://localhost:3001"
DESKTOP_ORIGIN = "http://tauri.localhost"
SWITCH = "Any page on this computer"
HEADING = "Browser access (CORS)"
TOAST = "A web page was blocked"
SECTION = 'section[data-settings-label="Browser access"]'
SECRETISH = re.compile(
    r"(sk-unsloth-[A-Za-z0-9_\-]+|Bearer\s+\S+|eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-\.]+)"
)

RESULTS: list[dict] = []
META: dict = {"launches": []}
OUT = Path("desktop-artifacts")
SELF_OK: list[tuple[str, bool, str]] = []


def scrub(text: str) -> str:
    return SECRETISH.sub("<redacted>", text)


def record(
    status: str,
    name: str,
    detail: str = "",
) -> None:
    detail = scrub(detail)
    RESULTS.append({"status": status, "name": name, "detail": detail})
    print(f"{status} {name}" + (f" :: {detail}" if detail else ""), flush = True)


def check(
    name: str,
    ok: bool,
    detail: str = "",
) -> bool:
    record("PASS" if ok else "FAIL", name, detail)
    return bool(ok)


def observe(name: str, detail: str) -> None:
    record("OBSERVE", name, detail)


def write_results(outcome: str) -> None:
    OUT.mkdir(parents = True, exist_ok = True)
    payload = {"outcome": outcome, "meta": META, "results": RESULTS}
    (OUT / "desktop-results.json").write_text(json.dumps(payload, indent = 2), encoding = "utf-8")


class SetupFail(Exception):
    pass


def setup_fail(message: str) -> None:
    raise SetupFail(message)


# ---------- local pages on localhost:3000 / :3001 ----------


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        return


class V6Server(http.server.ThreadingHTTPServer):
    address_family = socket.AF_INET6


def serve_pages(directory: Path, port: int) -> None:
    def handler(*args, **kwargs):
        return QuietHandler(*args, directory = str(directory), **kwargs)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target = server.serve_forever, daemon = True).start()
    try:
        v6 = V6Server(("::1", port), handler)
        threading.Thread(target = v6.serve_forever, daemon = True).start()
    except OSError:
        pass


FETCH_JS = """
async ([url, init]) => {
  try {
    const r = await fetch(url, Object.assign({cache: 'no-store', mode: 'cors'}, init));
    const t = await r.text();
    return {ok: true, status: r.status, len: t.length};
  } catch (e) {
    return {ok: false, err: String(e)};
  }
}
"""


class WebPages:
    """A separate real Chromium; each page is served from http://localhost:<port>."""

    def __init__(self, playwright):
        self.browser = playwright.chromium.launch()

    def open(self, origin: str):
        context = self.browser.new_context()
        page = context.new_page()
        console: list[str] = []
        page.on("console", lambda m: console.append(m.text) if m.type == "error" else None)
        response = page.goto(origin + "/index.html", wait_until = "load")
        if response is None or response.status != 200:
            setup_fail(f"test page at {origin} did not load")
        actual = page.evaluate("() => window.location.origin")
        if actual != origin:
            setup_fail(f"test page origin is {actual}, wanted {origin}")
        return context, page, console

    @staticmethod
    def fetches(page, console: list[str], base: str) -> dict:
        del console[:]
        out = {
            "simple": page.evaluate(FETCH_JS, [base + "/api/health", {}]),
            "preflight": page.evaluate(
                FETCH_JS,
                [
                    base + "/api/health",
                    {"headers": {"Authorization": "Bearer cors-probe", "X-Cors-Probe": "1"}},
                ],
            ),
        }
        page.wait_for_timeout(300)
        out["cors_console"] = next((c for c in console if "CORS" in c), "")
        return out

    def fresh(self, origin: str, base: str) -> dict:
        context, page, console = self.open(origin)
        try:
            return self.fetches(page, console, base)
        finally:
            context.close()

    def close(self) -> None:
        self.browser.close()


def describe(r: dict) -> str:
    parts = []
    for kind in ("simple", "preflight"):
        v = r[kind]
        parts.append(
            f"{kind}=" + (f"HTTP {v['status']}" if v["ok"] else "blocked(" + v["err"][:40] + ")")
        )
    if r.get("cors_console"):
        parts.append("console=" + r["cors_console"][:140])
    return " ".join(parts)


def is_blocked(r: dict) -> bool:
    return not r["simple"]["ok"] and not r["preflight"]["ok"] and "CORS" in r["cors_console"]


def is_allowed(r: dict) -> bool:
    return (
        r["simple"]["ok"]
        and r["simple"]["status"] == 200
        and r["preflight"]["ok"]
        and r["preflight"]["status"] == 200
    )


# ---------- processes ----------


def backend_procs() -> list[dict]:
    found = []
    for p in psutil.process_iter(["pid", "name", "cmdline", "ppid"]):
        try:
            cmd = p.info["cmdline"] or []
        except (psutil.Error, OSError):
            continue
        if "--api-only" in cmd and "studio" in cmd:
            found.append(
                {
                    "pid": p.info["pid"],
                    "name": p.info["name"],
                    "ppid": p.info["ppid"],
                    "cmdline": cmd,
                }
            )
    return found


def backend_port(procs: list[dict]) -> int | None:
    for b in procs:
        cmd = b["cmdline"]
        if "-p" in cmd:
            try:
                return int(cmd[cmd.index("-p") + 1])
            except (ValueError, IndexError):
                pass
    return None


def shown_cmd(cmd: list[str]) -> str:
    at = cmd.index("studio")
    head = [Path(c).name for c in cmd[:at]]
    return " ".join(head + cmd[at:])


def ancestors(pid: int) -> list[tuple[int, str]]:
    chain = []
    try:
        p = psutil.Process(pid)
        for _ in range(12):
            p = p.parent()
            if p is None:
                break
            chain.append((p.pid, p.name()))
    except (psutil.Error, OSError):
        pass
    return chain


def listener_pid(port: int) -> int | None:
    try:
        for c in psutil.net_connections(kind = "tcp"):
            if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port:
                return c.pid
    except (psutil.Error, OSError):
        pass
    return None


def health(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout = 5) as r:
            body = json.loads(r.read())
            return r.status == 200 and isinstance(body, dict)
    except Exception:
        return False


def cdp_up() -> bool:
    try:
        with urllib.request.urlopen(CDP + "/json/version", timeout = 3) as r:
            return r.status == 200
    except Exception:
        return False


def cdp_targets() -> list:
    try:
        with urllib.request.urlopen(CDP + "/json/list", timeout = 3) as r:
            return [t.get("url", "") for t in json.loads(r.read()) if t.get("type") == "page"]
    except Exception:
        return []


def webview_diagnostics() -> str:
    lines = []
    pids = []
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if p.info["name"] != "msedgewebview2.exe":
                continue
            cmd = " ".join(p.info["cmdline"] or [])
        except (psutil.Error, OSError):
            continue
        pids.append(p.info["pid"])
        if "--type=" not in cmd:
            lines.append(f"browser pid={p.info['pid']}: {cmd[:900]}")
    try:
        ports = sorted(
            {
                (c.pid, c.laddr.ip, c.laddr.port)
                for c in psutil.net_connections(kind = "tcp")
                if c.status == psutil.CONN_LISTEN and c.pid in pids
            }
        )
        lines.append(f"webview listening sockets: {ports}")
    except (psutil.Error, OSError) as e:
        lines.append(f"listening sockets unavailable: {e}")
    for root in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("APPDATA", "")):
        f = Path(root) / "ai.unsloth.studio" / "EBWebView" / "DevToolsActivePort"
        if root and f.is_file():
            lines.append(f"{f}: {f.read_text('utf-8', 'replace').split()[:1]}")
    return "\n".join(lines) or "no msedgewebview2.exe process"


POLICY_KEY = r"HKLM\Software\Policies\Microsoft\Edge\WebView2\AdditionalBrowserArguments"


def set_webview_policy() -> None:
    """WebView2 158 ignores WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS here; its per-app machine policy is honoured."""
    r = subprocess.run(
        [
            "reg",
            "add",
            POLICY_KEY,
            "/v",
            "unsloth-studio.exe",
            "/t",
            "REG_SZ",
            "/d",
            f"--remote-debugging-port={CDP_PORT}",
            "/f",
        ],
        capture_output = True,
        text = True,
        check = False,
    )
    if r.returncode != 0:
        setup_fail(
            "could not set the WebView2 AdditionalBrowserArguments policy: "
            + (r.stdout + r.stderr)[:200]
        )


def clear_webview_policy() -> None:
    subprocess.run(
        ["reg", "delete", POLICY_KEY, "/v", "unsloth-studio.exe", "/f"],
        stdout = subprocess.DEVNULL,
        stderr = subprocess.DEVNULL,
        check = False,
    )


def tauri_log() -> Path:
    return Path.home() / ".unsloth" / "studio" / "tauri.log"


def tauri_log_lines(pattern: str, start: int = 0) -> list[str]:
    try:
        data = tauri_log().read_bytes()[start:].decode("utf-8", "replace")
    except OSError:
        return []
    rx = re.compile(pattern)
    return [scrub(line.strip())[:300] for line in data.splitlines() if rx.search(line)]


def tauri_log_size() -> int:
    try:
        return tauri_log().stat().st_size
    except OSError:
        return 0


# ---------- the Desktop app ----------


class Desktop:
    def __init__(self, exe: Path, playwright, label: str):
        self.exe, self.pw, self.label = exe, playwright, label
        self.log_start = tauri_log_size()
        env = os.environ.copy()
        for name in (
            "UNSLOTH_STUDIO_HOME",
            "STUDIO_HOME",
            "UNSLOTH_CORS_ORIGINS",
            "UNSLOTH_CORS_ALLOW_LOOPBACK",
            "UNSLOTH_DESKTOP_PORT",
        ):
            env.pop(name, None)
        set_webview_policy()
        if cdp_up():
            setup_fail("CDP port already open before launch (a previous WebView2 is still alive)")
        if backend_procs():
            setup_fail("a backend process is already running before launch")
        self.stdout = (OUT / f"app-stdout-{label}.log").open("wb")
        self.proc = subprocess.Popen(
            [str(exe)],
            cwd = str(Path.home()),
            env = env,
            stdin = subprocess.DEVNULL,
            stdout = self.stdout,
            stderr = subprocess.STDOUT,
            creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        print(f"LAUNCH [{label}] {exe.name} pid={self.proc.pid}", flush = True)
        self.browser = None
        self.page = None
        self.port = None
        self.backend = []
        self.listener = None

    def alive(self) -> bool:
        return self.proc.poll() is None

    def wait_cdp(self, timeout_s: int = 120) -> None:
        end = time.time() + timeout_s
        while time.time() < end:
            if not self.alive():
                setup_fail(
                    f"desktop app exited with {self.proc.returncode} before its webview opened"
                )
            if cdp_up():
                print("WEBVIEW " + webview_diagnostics(), flush = True)
                return
            time.sleep(1)
        setup_fail("WebView2 never opened the remote debugging port\n" + webview_diagnostics())

    def attach(self, timeout_s: int = 240) -> None:
        end = time.time() + timeout_s
        urls: list = []
        while time.time() < end:
            if not self.alive():
                setup_fail(f"desktop app exited with {self.proc.returncode} before its page loaded")
            urls = cdp_targets()
            if not any(u.startswith(DESKTOP_ORIGIN) for u in urls):
                time.sleep(1)
                continue
            # A fresh connection each try: a target that navigated away from about:blank is not always updated in place.
            self.browser = self.pw.chromium.connect_over_cdp(CDP)
            for context in self.browser.contexts:
                for page in context.pages:
                    if page.url.startswith(DESKTOP_ORIGIN):
                        self.page = page
                        page.set_default_timeout(15000)
                        return
            try:
                self.browser.close()
            except Exception:  # noqa: BLE001
                pass
            self.browser = None
            time.sleep(2)
        setup_fail(f"no Desktop webview page found over CDP (targets: {urls})")

    def wait_backend(self, timeout_s: int = 900) -> None:
        end = time.time() + timeout_s
        while time.time() < end:
            if not self.alive():
                setup_fail(
                    f"desktop app exited with {self.proc.returncode} while starting its backend"
                )
            procs = backend_procs()
            port = backend_port(procs)
            if port and health(port):
                self.backend, self.port = procs, port
                self.listener = listener_pid(port)
                return
            time.sleep(2)
        self.shot("setup-no-backend")
        setup_fail(
            "the Desktop app never brought up a healthy backend; body text: "
            + self.body_text()[:400]
        )

    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def pids(self) -> tuple:
        return (tuple(sorted(b["pid"] for b in backend_procs())), listener_pid(self.port))

    def body_text(self) -> str:
        try:
            return self.page.evaluate("() => document.body ? document.body.innerText : ''") or ""
        except Exception as e:  # noqa: BLE001
            return f"<no text: {e}>"

    def shot(self, name: str) -> str:
        OUT.mkdir(parents = True, exist_ok = True)
        path = OUT / f"{name}.png"
        try:
            self.page.screenshot(path = str(path))
        except Exception as e:  # noqa: BLE001
            print(f"SHOT-FAIL {name}: {str(e)[:200]}", flush = True)
            return ""
        return path.name

    def os_shot(self, name: str) -> None:
        try:
            from PIL import ImageGrab
            ImageGrab.grab().save(str(OUT / f"{name}.png"))
        except Exception as e:  # noqa: BLE001
            print(f"OS-SHOT-SKIP {name}: {str(e)[:160]}", flush = True)

    # --- UI helpers (real input events through the webview) ---

    def settings_open(self) -> bool:
        return self.page.locator('[data-testid="settings-tab-remote-lan"]').first.is_visible()

    def dismiss_onboarding(self) -> bool:
        dialog = self.page.locator('[role="dialog"]').filter(has_text = "Set up Unsloth")
        if dialog.count() and dialog.first.is_visible():
            close = dialog.first.locator('button[aria-label="Close"]')
            if close.count():
                close.first.click()
                self.page.wait_for_timeout(800)
                return True
        return False

    def settings_button(self):
        for sel in (
            'button[aria-label="Settings"]',
            'button:has-text("Settings")',
            '[aria-label="Settings"]',
        ):
            loc = self.page.locator(sel)
            for i in range(loc.count()):
                if loc.nth(i).is_visible():
                    return loc.nth(i)
        return None

    def wait_main_ui(self, timeout_s: int = 600) -> None:
        end = time.time() + timeout_s
        dismissed = 0
        while time.time() < end:
            if not self.alive():
                setup_fail(f"desktop app exited with {self.proc.returncode} before the main UI")
            try:
                if self.dismiss_onboarding():
                    dismissed += 1
                    continue
                if self.settings_open() or self.settings_button() is not None:
                    late = False
                    for _ in range(8):
                        self.page.wait_for_timeout(1000)
                        if self.dismiss_onboarding():
                            dismissed += 1
                            late = True
                            break
                    if late:
                        continue
                    META.setdefault("onboarding_dismissed", {})[self.label] = dismissed
                    return
            except Exception as e:  # noqa: BLE001
                print(f"WAIT-UI retry: {str(e)[:160]}", flush = True)
            time.sleep(1)
        self.shot(f"setup-no-main-ui-{self.label}")
        setup_fail(
            "the Desktop window never reached the main UI; body text: " + self.body_text()[:600]
        )

    def open_settings(self) -> None:
        if self.settings_open():
            return
        for _ in range(3):
            self.dismiss_onboarding()
            button = self.settings_button()
            if button is not None:
                button.click()
                try:
                    self.page.locator('[data-testid="settings-tab-remote-lan"]').first.wait_for(
                        state = "visible", timeout = 10000
                    )
                    return
                except Exception:  # noqa: BLE001
                    pass
            self.page.wait_for_timeout(1000)
        self.shot(f"setup-settings-would-not-open-{self.label}")
        setup_fail(
            "Settings would not open in the Desktop window; body text: " + self.body_text()[:400]
        )

    def close_settings(self) -> None:
        for _ in range(3):
            if not self.settings_open():
                return
            self.page.keyboard.press("Escape")
            self.page.wait_for_timeout(700)

    def open_tab(self, tab: str) -> None:
        self.open_settings()
        self.page.locator(f'[data-testid="settings-tab-{tab}"]').first.click()
        self.page.wait_for_timeout(1500)

    def center(self, locator) -> None:
        locator.evaluate("el => el.scrollIntoView({block: 'center', inline: 'nearest'})")
        self.page.wait_for_timeout(400)

    def cors_heading(self):
        return self.page.get_by_role("heading", name = HEADING)

    def open_cors_section(self, timeout_ms: int = 15000) -> bool:
        self.open_tab("remote-lan")
        heading = self.cors_heading()
        try:
            heading.first.wait_for(state = "visible", timeout = timeout_ms)
        except Exception:  # noqa: BLE001
            return False
        self.center(heading.first)
        return True

    def switch(self):
        return self.page.get_by_role("switch", name = SWITCH)

    def switch_state(self) -> str | None:
        sw = self.switch()
        return sw.first.get_attribute("aria-checked") if sw.count() else None

    def set_switch(self, on: bool) -> bool:
        sw = self.switch().first
        self.center(sw)
        want = "true" if on else "false"
        if sw.get_attribute("aria-checked") == want:
            return False
        sw.click()
        end = time.time() + 10
        while time.time() < end:
            if sw.get_attribute("aria-checked") == want:
                return True
            time.sleep(0.2)
        return False

    def origin_listed(self, origin: str) -> bool:
        return self.page.locator(SECTION).get_by_role("button", name = f"Remove {origin}").count() > 0

    def add_origin(self, origin: str) -> bool:
        section = self.page.locator(SECTION)
        box = section.get_by_label("Web address to allow")
        self.center(box.first)
        box.first.click()
        box.first.fill(origin)
        section.get_by_role("button", name = "Add", exact = True).first.click()
        end = time.time() + 10
        while time.time() < end:
            if self.origin_listed(origin):
                return True
            time.sleep(0.2)
        return False

    def remove_origin(self, origin: str) -> bool:
        button = self.page.locator(SECTION).get_by_role("button", name = f"Remove {origin}").first
        self.center(button)
        button.click()
        end = time.time() + 10
        while time.time() < end:
            if not self.origin_listed(origin):
                return True
            time.sleep(0.2)
        return False

    def section_error(self) -> str:
        err = self.page.locator(SECTION).locator("p.text-destructive")
        return err.first.inner_text() if err.count() else ""

    def self_check(self, state: str) -> None:
        """Check 7: the Desktop UI's own origin keeps reaching its backend in this state."""
        try:
            origin = self.page.evaluate("() => window.location.origin")
            r = self.page.evaluate(FETCH_JS, [self.base() + "/api/health", {}])
            p = self.page.evaluate(
                FETCH_JS,
                [
                    self.base() + "/api/health",
                    {"headers": {"Authorization": "Bearer cors-probe", "X-Cors-Probe": "1"}},
                ],
            )
            ok = (
                origin == DESKTOP_ORIGIN
                and r.get("ok")
                and r.get("status") == 200
                and p.get("ok")
                and p.get("status") == 200
            )
            err = self.section_error() if self.settings_open() else ""
            ok = bool(ok) and not err
            detail = (
                f"origin={origin} simple={r.get('status', r.get('err'))} preflight={p.get('status', p.get('err'))}"
                + (f" section_error={err[:80]}" if err else "")
            )
        except Exception as e:  # noqa: BLE001
            ok, detail = False, f"{type(e).__name__}: {str(e)[:160]}"
        SELF_OK.append((state, bool(ok), detail))
        print(f"SELF [{state}] {'ok' if ok else 'NOT OK'} {detail}", flush = True)

    # --- quit ---

    def quit(self) -> str:
        how = "window Close button"
        old_backend = [b["pid"] for b in backend_procs()]
        try:
            self.close_settings()
            self.page.locator('button[aria-label="Close window"]').first.click(timeout = 8000)
        except Exception as e:  # noqa: BLE001
            how = f"taskkill (Close button not clickable: {str(e)[:80]})"
        try:
            self.browser.close()
        except Exception:  # noqa: BLE001
            pass
        self.browser = self.page = None
        try:
            self.proc.wait(timeout = 45)
        except subprocess.TimeoutExpired:
            how = (
                "taskkill /T /F after the Close button did not end the process in 45s"
                if how.startswith("window")
                else how
            )
            subprocess.run(
                ["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                stdout = subprocess.DEVNULL,
                stderr = subprocess.DEVNULL,
                check = False,
            )
            try:
                self.proc.wait(timeout = 30)
            except subprocess.TimeoutExpired:
                setup_fail("could not stop the Desktop app")
        end = time.time() + 45
        while time.time() < end and (backend_procs() or cdp_up()):
            time.sleep(1)
        leftover = backend_procs()
        if leftover:
            how += f"; backend pids {[b['pid'] for b in leftover]} outlived the app and were killed"
            for b in leftover:
                subprocess.run(
                    ["taskkill", "/PID", str(b["pid"]), "/T", "/F"],
                    stdout = subprocess.DEVNULL,
                    stderr = subprocess.DEVNULL,
                    check = False,
                )
        if cdp_up():
            for p in psutil.process_iter(["name", "cmdline"]):
                try:
                    if p.info["name"] == "msedgewebview2.exe" and "ai.unsloth.studio" in " ".join(
                        p.info["cmdline"] or []
                    ):
                        p.kill()
                except (psutil.Error, OSError):
                    pass
        end = time.time() + 30
        while time.time() < end and (
            backend_procs() or cdp_up() or any(psutil.pid_exists(pid) for pid in old_backend)
        ):
            time.sleep(1)
        if backend_procs() or cdp_up():
            setup_fail("backend or WebView2 still alive after quitting the Desktop app")
        self.stdout.close()
        print(f"QUIT [{self.label}] via {how}", flush = True)
        return how

    def kill(self) -> None:
        try:
            if self.browser:
                self.browser.close()
        except Exception:  # noqa: BLE001
            pass
        subprocess.run(
            ["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
            stdout = subprocess.DEVNULL,
            stderr = subprocess.DEVNULL,
            check = False,
        )
        for b in backend_procs():
            subprocess.run(
                ["taskkill", "/PID", str(b["pid"]), "/T", "/F"],
                stdout = subprocess.DEVNULL,
                stderr = subprocess.DEVNULL,
                check = False,
            )
        try:
            self.stdout.close()
        except Exception:  # noqa: BLE001
            pass


def launch(exe: Path, pw, label: str) -> Desktop:
    app = Desktop(exe, pw, label)
    try:
        app.wait_cdp()
        app.attach()
        app.wait_backend()
        app.wait_main_ui()
    except BaseException:
        app.kill()
        raise
    info = {
        "label": label,
        "app_pid": app.proc.pid,
        "port": app.port,
        "backend": [
            {"pid": b["pid"], "name": b["name"], "cmd": shown_cmd(b["cmdline"])}
            for b in app.backend
        ],
        "listener_pid": app.listener,
        "page_url": app.page.url,
    }
    META["launches"].append(info)
    print(
        f"READY [{label}] port={app.port} backend={[(b['pid'], b['name']) for b in app.backend]} "
        f"listener={app.listener} url={app.page.url}",
        flush = True,
    )
    return app


def guarded(name: str, fn) -> None:
    try:
        fn()
    except SetupFail:
        raise
    except Exception as e:  # noqa: BLE001
        check(name, False, f"{type(e).__name__}: {str(e)[:300]}")


def main() -> int:
    global OUT
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", required = True)
    parser.add_argument("--out", default = "desktop-artifacts")
    args = parser.parse_args()
    OUT = Path(args.out).resolve()
    OUT.mkdir(parents = True, exist_ok = True)
    exe = Path(args.exe).resolve()
    META["exe"] = exe.name
    META["sha"] = os.environ.get("GITHUB_SHA", "")
    META["arm"] = os.environ.get("PROBE_ARM", "")

    pages_dir = OUT / "_pages"
    pages_dir.mkdir(exist_ok = True)
    (pages_dir / "index.html").write_text(
        "<!doctype html><title>cors probe</title><p>cors probe page</p>", encoding = "utf-8"
    )
    app = None
    try:
        if not exe.is_file():
            setup_fail(f"no Desktop binary at {exe}")
        managed = Path.home() / ".unsloth" / "studio" / "unsloth_studio" / "Scripts" / "unsloth.exe"
        if not managed.is_file():
            setup_fail(f"no managed backend CLI at {managed}")
        for port in (3000, 3001):
            serve_pages(pages_dir, port)

        with sync_playwright() as pw:
            web = WebPages(pw)
            app = launch(exe, pw, "launch1")
            page = app.page

            # ---- 1. launch, own backend, own sign-in ----
            b = app.backend
            chain = ancestors(b[0]["pid"]) if b else []
            spawned = tauri_log_lines(r"start_managed_server spawned", app.log_start)
            child_of_app = any(pid == app.proc.pid for pid, _ in chain)
            cmd = shown_cmd(b[0]["cmdline"])
            check(
                "D1a Desktop app launched and started its own backend with --api-only",
                "--api-only" in cmd and "127.0.0.1" in cmd and (child_of_app or bool(spawned)),
                f"cmd `{cmd}` pid={b[0]['pid']} listener_pid={app.listener} port={app.port} "
                f"child_of_app(pid {app.proc.pid})={child_of_app} ancestors={chain[:4]} tauri.log: {spawned[-1:] or 'no spawn line'}",
            )
            for _ in range(30):
                if page.evaluate("() => !!window.localStorage.getItem('unsloth_auth_token')"):
                    break
                time.sleep(1)
            facts = page.evaluate("""() => ({
                origin: window.location.origin, path: window.location.pathname,
                tauri: ('__TAURI_INTERNALS__' in window) || ('__TAURI__' in window),
                password_inputs: document.querySelectorAll('input[type=password]').length,
                has_session: !!window.localStorage.getItem('unsloth_auth_token'),
                visibility: document.visibilityState, ua: navigator.userAgent,
                w: window.innerWidth, h: window.innerHeight})""")
            META["webview"] = facts
            auth_lines = tauri_log_lines(r"Desktop auth:", app.log_start)
            pre_lines = tauri_log_lines(r"desktop_preflight completed", app.log_start)
            check(
                "D1b real WebView2 window is the Tauri shell on its own origin",
                facts["origin"] == DESKTOP_ORIGIN and facts["tauri"] and "Edg/" in facts["ua"],
                f"origin={facts['origin']} tauri_global={facts['tauri']} ua=...{facts['ua'][-60:]} window={facts['w']}x{facts['h']}",
            )
            check(
                "D1c main UI reached with Desktop's own owner sign-in (no password typed)",
                facts["path"] not in ("/login", "/change-password")
                and facts["password_inputs"] == 0
                and facts["has_session"]
                and any("exchanging desktop secret" in line for line in auth_lines),
                f"path={facts['path']} password_inputs={facts['password_inputs']} session_in_webview={facts['has_session']} "
                f"tauri.log: {auth_lines[-2:]} {pre_lines[-1:]}",
            )
            app.shot("01-main-ui")
            app.os_shot("01-os-desktop")
            app.self_check("default")

            # ---- 2. Settings sections ----
            has_section = app.open_cors_section()
            sw0 = app.switch_state() if has_section else None
            shot = app.shot("02-remote-lan-cors-section")
            check(
                "D2a Settings > Remote & LAN shows the 'Browser access (CORS)' section",
                has_section and sw0 is not None,
                f"heading_visible={has_section} switch aria-checked={sw0} remote_lan_tab_open={app.settings_open()} shot={shot}",
            )
            if not has_section:
                observe(
                    "D2a Remote & LAN tab text (section absent)",
                    " | ".join(
                        t.strip() for t in page.locator("h1,h2,h3").all_inner_texts() if t.strip()
                    )[:300],
                )
            app.open_tab("api-keys")
            link = page.get_by_role("button", name = "Open in Remote & LAN")
            has_link = False
            try:
                link.first.wait_for(state = "visible", timeout = 10000)
                has_link = True
                app.center(link.first)
            except Exception:  # noqa: BLE001
                pass
            shot = app.shot("03-api-tab-cors-link-row")
            row_text = page.get_by_text(HEADING, exact = True).count()
            landed = False
            if has_link:
                link.first.click()
                try:
                    app.cors_heading().first.wait_for(state = "visible", timeout = 10000)
                    landed = True
                except Exception:  # noqa: BLE001
                    pass
            check(
                "D2b Settings > API shows the Desktop-only 'Browser access (CORS)' link row and it opens the section",
                has_link and row_text > 0 and landed,
                f"link_button_visible={has_link} row_label_count={row_text} click_lands_on_cors_section={landed} shot={shot}",
            )
            app.close_settings()

            # ---- 3. another page is blocked by default ----
            ctx1, p1, console1 = web.open(O1)
            r = web.fetches(p1, console1, app.base())
            check(
                "D3 page on http://localhost:3000 is blocked by default (simple GET and preflighted GET)",
                is_blocked(r),
                f"{O1} -> {describe(r)}",
            )

            # ---- 4. toast in the Desktop window ----
            toast = page.locator("[data-sonner-toast]").filter(has_text = TOAST).filter(has_text = O1)
            seen = False
            t0 = time.time()
            try:
                toast.first.wait_for(state = "visible", timeout = 40000)
                seen = True
            except Exception:  # noqa: BLE001
                pass
            vis = page.evaluate("() => document.visibilityState")
            text = " / ".join(toast.first.inner_text().split("\n")) if seen else ""
            shot = app.shot("04-toast-web-page-was-blocked")
            app.os_shot("04-os-desktop-toast")
            check(
                "D4 'A web page was blocked' toast for http://localhost:3000 appears in the Desktop window",
                seen,
                f"toast_text='{text[:160]}' after={time.time() - t0:.1f}s visibilityState={vis} shot={shot}",
            )
            if seen:

                def review() -> None:
                    toast.first.get_by_role("button", name = "Review").click()
                    app.cors_heading().first.wait_for(state = "visible", timeout = 10000)
                    page.wait_for_timeout(800)
                    listed = (
                        page.locator(SECTION).get_by_text("Blocked just now").count() > 0
                        and page.locator(SECTION).locator("code", has_text = O1).count() > 0
                    )
                    s = app.shot("05-toast-review-opens-blocked-list")
                    check(
                        "D4b toast 'Review' opens the CORS section listing the blocked origin",
                        listed,
                        f"shot={s}",
                    )

                guarded(
                    "D4b toast 'Review' opens the CORS section listing the blocked origin", review
                )

            # ---- 5. flip the setting in the Desktop window ----
            if not app.open_cors_section(8000):
                check(
                    "D5a 'Any page on this computer' switch on -> same page allowed, no restart",
                    False,
                    "the 'Browser access (CORS)' section is absent, so the origin cannot be allowed from the Desktop UI",
                )
                check(
                    "D5b switch off -> blocked again (fresh browser context)",
                    False,
                    "section absent",
                )
                check(
                    "D5c add exact origin http://localhost:3000 in the Desktop UI -> allowed; :3001 still blocked",
                    False,
                    "section absent",
                )
                check("D5d remove the origin -> blocked", False, "section absent")
                check(
                    "D6 saved setting survives quitting and relaunching the Desktop app",
                    False,
                    "section absent: nothing can be saved from the Desktop UI",
                )
            else:

                def d5a() -> None:
                    before = app.pids()
                    changed = app.set_switch(True)
                    state = app.switch_state()
                    r = web.fetches(p1, console1, app.base())
                    after = app.pids()
                    s = app.shot("06-switch-on")
                    app.self_check("loopback switch on")
                    check(
                        "D5a 'Any page on this computer' switch on -> same page allowed, no restart",
                        changed
                        and state == "true"
                        and is_allowed(r)
                        and before == after
                        and app.alive(),
                        f"clicked={changed} aria-checked={state} same page {O1} -> {describe(r)} "
                        f"backend pids before={before} after={after} app_alive={app.alive()} shot={s}",
                    )

                guarded(
                    "D5a 'Any page on this computer' switch on -> same page allowed, no restart",
                    d5a,
                )

                def d5b() -> None:
                    changed = app.set_switch(False)
                    state = app.switch_state()
                    r = web.fresh(O1, app.base())
                    app.self_check("loopback switch off")
                    check(
                        "D5b switch off -> blocked again (fresh browser context)",
                        changed and state == "false" and is_blocked(r),
                        f"clicked={changed} aria-checked={state} fresh {O1} -> {describe(r)}",
                    )

                guarded("D5b switch off -> blocked again (fresh browser context)", d5b)

                def d5c() -> None:
                    before = app.pids()
                    added = app.add_origin(O1)
                    r1 = web.fresh(O1, app.base())
                    r2 = web.fresh(O2, app.base())
                    s = app.shot("07-exact-origin-added")
                    app.self_check("exact origin added")
                    check(
                        "D5c add exact origin http://localhost:3000 in the Desktop UI -> allowed; :3001 still blocked",
                        added and is_allowed(r1) and is_blocked(r2) and before == app.pids(),
                        f"listed_in_ui={added} {O1} -> {describe(r1)} ; {O2} -> {describe(r2)} same_backend={before == app.pids()} shot={s}",
                    )

                guarded(
                    "D5c add exact origin http://localhost:3000 in the Desktop UI -> allowed; :3001 still blocked",
                    d5c,
                )

                def d5d() -> None:
                    removed = app.remove_origin(O1)
                    r = web.fresh(O1, app.base())
                    app.self_check("exact origin removed")
                    check(
                        "D5d remove the origin -> blocked",
                        removed and is_blocked(r),
                        f"removed_from_ui={removed} fresh {O1} -> {describe(r)}",
                    )

                guarded("D5d remove the origin -> blocked", d5d)

                # ---- 6. quit and relaunch ----
                def d6() -> None:
                    nonlocal app, page
                    if not app.settings_open() or not app.cors_heading().count():
                        app.open_cors_section()
                    added = app.origin_listed(O1) or app.add_origin(O1)
                    old = app.pids()
                    old_port = app.port
                    app.shot("08-before-quit-origin-saved")
                    how = app.quit()
                    app = launch(exe, pw, "launch2")
                    page = app.page
                    new = app.pids()
                    r1 = web.fresh(O1, app.base())
                    r2 = web.fresh(O2, app.base())
                    app.self_check("after relaunch 1")
                    shown = app.open_cors_section() and app.origin_listed(O1)
                    state = app.switch_state()
                    s = app.shot("09-after-relaunch-origin-still-listed")
                    path = page.evaluate("() => window.location.pathname")
                    check(
                        "D6a exact origin saved in the Desktop UI survives quit + relaunch (applies before any click, UI shows it)",
                        added
                        and is_allowed(r1)
                        and is_blocked(r2)
                        and shown
                        and state == "false"
                        and not set(old[0]) & set(new[0]),
                        f"quit via {how}; backend pids {old} -> {new} port {old_port} -> {app.port}; {O1} -> {describe(r1)} ; "
                        f"{O2} -> {describe(r2)} ; ui_lists_origin={shown} switch={state} path={path} shot={s}",
                    )
                    removed = app.remove_origin(O1)
                    turned_on = app.set_switch(True)
                    old = app.pids()
                    app.shot("10-before-quit-switch-on")
                    how = app.quit()
                    app = launch(exe, pw, "launch3")
                    page = app.page
                    new = app.pids()
                    r2 = web.fresh(O2, app.base())
                    app.self_check("after relaunch 2")
                    opened = app.open_cors_section()
                    state = app.switch_state()
                    gone = not app.origin_listed(O1)
                    s = app.shot("11-after-relaunch-switch-still-on")
                    check(
                        "D6b loopback switch saved in the Desktop UI survives quit + relaunch (applies before any click, UI shows it)",
                        removed
                        and turned_on
                        and is_allowed(r2)
                        and opened
                        and state == "true"
                        and gone
                        and not set(old[0]) & set(new[0]),
                        f"quit via {how}; backend pids {old} -> {new}; {O2} -> {describe(r2)} ; switch={state} "
                        f"removed_origin_still_gone={gone} shot={s}",
                    )
                    off = app.set_switch(False)
                    r = web.fresh(O1, app.base())
                    app.self_check("final default")
                    check(
                        "D6c switch off after relaunch -> blocked again (left as found)",
                        off and is_blocked(r),
                        f"clicked={off} fresh {O1} -> {describe(r)}",
                    )

                guarded("D6 saved setting survives quitting and relaunching the Desktop app", d6)

            # ---- 7. the Desktop UI itself was never locked out ----
            bad = [f"{state}: {detail}" for state, ok, detail in SELF_OK if not ok]
            auth_fail = tauri_log_lines(r"(?i)desktop auth failed|auth failure", 0)
            check(
                "D7 the Desktop UI kept working in every state (origin http://tauri.localhost never locked out)",
                len(SELF_OK) >= 2 and not bad and app.alive(),
                f"{len(SELF_OK)} states checked: {[s for s, _, _ in SELF_OK]} failures={bad} "
                f"tauri.log auth failures={len(auth_fail)}",
            )
            try:
                ctx1.close()
            except Exception:  # noqa: BLE001
                pass
            web.close()
            app.kill()
            app = None
    except SetupFail as e:
        print(f"SETUP-FAIL {scrub(str(e))} (harness/infra, VOID, not product evidence)", flush = True)
        META["setup_fail"] = scrub(str(e))
        if app is not None:
            app.kill()
        for name in sorted(OUT.glob("app-stdout-*.log")):
            try:
                tail = name.read_text("utf-8", "replace").splitlines()[-40:]
                print(
                    f"--- {name.name} (tail) ---\n" + "\n".join(scrub(line)[:300] for line in tail),
                    flush = True,
                )
            except OSError:
                pass
        print(
            "--- tauri.log (filtered) ---\n"
            + "\n".join(
                tauri_log_lines(
                    r"preflight|Desktop auth|start_managed_server|disposition|ERROR|WARN", 0
                )[-40:]
            ),
            flush = True,
        )
        write_results("setup-fail")
        return 2
    finally:
        if app is not None:
            app.kill()
        clear_webview_policy()

    excerpt = tauri_log_lines(
        r"desktop_preflight completed|Desktop auth:|start_managed_server spawned", 0
    )
    (OUT / "tauri-log-excerpt.txt").write_text("\n".join(excerpt) + "\n", encoding = "utf-8")
    failed = [r["name"] for r in RESULTS if r["status"] == "FAIL"]
    passed = sum(1 for r in RESULTS if r["status"] == "PASS")
    write_results("fail" if failed else "pass")
    print(f"SUMMARY pass={passed} fail={len(failed)}", flush = True)
    for name in failed:
        print(f"FAILED {name}", flush = True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
