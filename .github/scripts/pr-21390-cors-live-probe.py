#!/usr/bin/env python3
# PR 21390 live probe: owner-managed CORS origins on a Desktop-style api-only backend.
# Never prints passwords, tokens or API keys.
from __future__ import annotations

import http.server
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

NEW_PASSWORD = "CorsProbe-" + uuid.uuid4().hex[:12] + "-Pw1!"
TAURI_ORIGINS = ("http://tauri.localhost", "tauri://localhost")
ROUTE = "/api/settings/cors-origins"
MCP_REFUSAL = "Origin not allowed for Unsloth Studio MCP"

RESULTS: list[dict] = []
LAUNCHES = 0


def record(
    status: str,
    name: str,
    detail: str = "",
) -> None:
    RESULTS.append({"status": status, "name": name, "detail": detail})
    line = f"{status} {name}" + (f" :: {detail}" if detail else "")
    print(line, file = sys.stderr if status == "FAIL" else sys.stdout, flush = True)


def check(
    name: str,
    ok: bool,
    detail: str = "",
) -> bool:
    record("PASS" if ok else "FAIL", name, detail)
    return bool(ok)


def observe(name: str, detail: str) -> None:
    record("OBSERVE", name, detail)


def setup_fail(message: str) -> None:
    print(
        f"SETUP-FAIL {message} (harness/infra, VOID, not product evidence)",
        file = sys.stderr,
        flush = True,
    )
    write_results("setup-fail")
    raise SystemExit(2)


def write_results(outcome: str) -> None:
    out = Path(os.environ.get("STUDIO_ARTIFACT_DIR", "studio-live-artifacts")).resolve()
    out.mkdir(parents = True, exist_ok = True)
    payload = {"outcome": outcome, "launches": LAUNCHES, "results": RESULTS}
    (out / "cors-probe-results.json").write_text(json.dumps(payload, indent = 2), encoding = "utf-8")


def free_port(preferred: int | None = None) -> int:
    for candidate in ([preferred] if preferred else []) + [0]:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.bind(("127.0.0.1", candidate))
                return int(sock.getsockname()[1])
        except OSError:
            continue
    setup_fail("no free port")
    return 0


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def find_unsloth_bin(home: Path) -> Path:
    override = os.environ.get("STUDIO_UNSLOTH_BIN")
    if override:
        return Path(override)
    candidates = [
        home / "bin" / "unsloth",
        home / "bin" / "unsloth.exe",
        home / "unsloth_studio" / "bin" / "unsloth",
        home / "unsloth_studio" / "Scripts" / "unsloth.exe",
    ]
    candidates.extend(home.glob(".venv*/bin/unsloth"))
    candidates.extend(home.glob(".venv*/Scripts/unsloth.exe"))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    setup_fail(f"could not find the unsloth CLI under {home}")
    return Path()


class Backend:
    def __init__(
        self,
        home: Path,
        log_dir: Path,
        label: str,
        extra_env: dict[str, str] | None = None,
    ):
        global LAUNCHES
        LAUNCHES += 1
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.label = label
        self.log_path = log_dir / f"studio-{LAUNCHES:02d}-{label}.log"
        env = os.environ.copy()
        env["UNSLOTH_STUDIO_HOME"] = str(home)
        env["UNSLOTH_DESKTOP_MANAGED"] = "1"
        for name in (
            "STUDIO_HOME",
            "UNSLOTH_CORS_ORIGINS",
            "UNSLOTH_CORS_ALLOW_LOOPBACK",
            "UNSLOTH_SECURE",
            "UNSLOTH_API_ONLY",
            "UNSLOTH_STUDIO_ENABLE_MCP",
        ):
            env.pop(name, None)
        env.update(extra_env or {})
        cmd = [
            str(find_unsloth_bin(home)),
            "studio",
            "--api-only",
            "-H",
            "127.0.0.1",
            "-p",
            str(self.port),
        ]
        kwargs: dict = {"stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL, "env": env}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
        else:
            kwargs["start_new_session"] = True
        shown = " ".join(["unsloth", *cmd[1:]])
        extras = " ".join(f"{k}={v}" for k, v in (extra_env or {}).items())
        print(f"LAUNCH #{LAUNCHES} [{label}] {extras + ' ' if extras else ''}{shown}", flush = True)
        with self.log_path.open("w", encoding = "utf-8") as handle:
            self.proc = subprocess.Popen(cmd, stdout = handle, **kwargs)
        self.wait_health()

    def wait_health(self, timeout_s: int = 420) -> None:
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if self.proc.poll() is not None:
                setup_fail(
                    f"backend [{self.label}] exited with {self.proc.returncode} before it was healthy"
                )
            try:
                r = httpx.get(self.base + "/api/health", timeout = 5)
                if (
                    r.status_code == 200
                    and isinstance(r.json(), dict)
                    and r.json().get("status") == "healthy"
                ):
                    print(
                        f"HEALTH [{self.label}] pid={self.proc.pid} port={self.port} JSON healthy",
                        flush = True,
                    )
                    return
            except Exception:
                pass
            time.sleep(2)
        setup_fail(f"backend [{self.label}] gave no JSON health within {timeout_s}s")

    def alive(self) -> bool:
        return self.proc.poll() is None and port_open(self.port)

    def stop(self) -> None:
        if self.proc.poll() is None:
            if os.name == "nt":
                try:
                    self.proc.send_signal(signal.CTRL_BREAK_EVENT)  # type: ignore[attr-defined]
                    self.proc.wait(timeout = 20)
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    pass
                subprocess.run(
                    ["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                    stdout = subprocess.DEVNULL,
                    stderr = subprocess.DEVNULL,
                    check = False,
                )
            else:
                try:
                    os.killpg(os.getpgid(self.proc.pid), signal.SIGTERM)
                except OSError:
                    self.proc.terminate()
            try:
                self.proc.wait(timeout = 30)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    self.proc.kill()
                else:
                    try:
                        os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
                    except OSError:
                        self.proc.kill()
                self.proc.wait(timeout = 15)
        deadline = time.time() + 30
        while time.time() < deadline and port_open(self.port):
            time.sleep(1)
        if port_open(self.port):
            setup_fail(f"backend [{self.label}] port {self.port} still open after stop")
        print(f"STOPPED [{self.label}] pid={self.proc.pid} port={self.port} closed", flush = True)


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


class Browser:
    def __init__(self, playwright, api_key_holder: dict):
        self.browser = playwright.chromium.launch()
        self.keys = api_key_holder

    def fetches(self, origin: str, base: str) -> dict:
        """simple GET, preflighted GET with Authorization, POST with a JSON body, from a page at `origin`, in a fresh context."""
        context = self.browser.new_context()
        console: list[str] = []
        try:
            page = context.new_page()
            page.on("console", lambda m: console.append(m.text) if m.type == "error" else None)
            response = page.goto(origin + "/index.html", wait_until = "load")
            if response is None or response.status != 200:
                setup_fail(f"test page at {origin} did not load")
            actual = page.evaluate("() => window.location.origin")
            if actual != origin:
                setup_fail(f"test page origin is {actual}, wanted {origin}")
            auth = {"Authorization": "Bearer " + self.keys["api_key"]}
            out = {
                "simple": page.evaluate(FETCH_JS, [base + "/api/health", {}]),
                "auth": page.evaluate(FETCH_JS, [base + "/v1/models", {"headers": auth}]),
                "post": page.evaluate(
                    FETCH_JS,
                    [
                        base + "/v1/chat/completions",
                        {
                            "method": "POST",
                            "headers": {**auth, "Content-Type": "application/json"},
                            "body": json.dumps(
                                {
                                    "model": "cors-probe-none",
                                    "messages": [{"role": "user", "content": "hi"}],
                                }
                            ),
                        },
                    ],
                ),
            }
            page.wait_for_timeout(200)
            out["cors_console"] = next((c for c in console if "CORS" in c), "")
            return out
        finally:
            context.close()

    def close(self) -> None:
        self.browser.close()


def scrub(text: str, keys: dict) -> str:
    for value in keys.values():
        if value:
            text = text.replace(value, "<redacted>")
    return text


def describe(result: dict, keys: dict) -> str:
    parts = []
    for kind in ("simple", "auth", "post"):
        r = result[kind]
        parts.append(
            f"{kind}=" + (f"HTTP {r['status']}" if r["ok"] else "blocked(" + r["err"][:40] + ")")
        )
    if result.get("cors_console"):
        parts.append("console=" + scrub(result["cors_console"], keys)[:150])
    return " ".join(parts)


def expect_blocked(browser: Browser, name: str, origin: str, base: str) -> bool:
    r = browser.fetches(origin, base)
    ok = (
        not r["simple"]["ok"]
        and not r["auth"]["ok"]
        and not r["post"]["ok"]
        and "CORS" in r["cors_console"]
    )
    return check(name, ok, f"page {origin} -> {describe(r, browser.keys)}")


def expect_allowed(browser: Browser, name: str, origin: str, base: str) -> bool:
    r = browser.fetches(origin, base)
    ok = (
        r["simple"]["ok"]
        and r["simple"]["status"] == 200
        and r["auth"]["ok"]
        and r["auth"]["status"] == 200
        and r["post"]["ok"]
        and r["post"]["status"] not in (401, 403)
    )
    return check(name, ok, f"page {origin} -> {describe(r, browser.keys)}")


def tauri_ok(name: str, base: str) -> bool:
    details, ok = [], True
    for origin in TAURI_ORIGINS:
        simple = httpx.get(base + "/api/health", headers = {"Origin": origin}, timeout = 30)
        pre = httpx.options(
            base + "/v1/models",
            timeout = 30,
            headers = {
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        a, b = (
            simple.headers.get("access-control-allow-origin"),
            pre.headers.get("access-control-allow-origin"),
        )
        ok = (
            ok
            and simple.status_code == 200
            and a == origin
            and pre.status_code == 200
            and b == origin
        )
        details.append(
            f"{origin}: GET {simple.status_code} ACAO={a}; preflight {pre.status_code} ACAO={b}"
        )
    return check(name, ok, " | ".join(details))


def login(base: str, password: str) -> tuple[dict, str]:
    with httpx.Client(timeout = 60) as client:
        r = client.post(
            base + "/api/auth/login", json = {"username": "unsloth", "password": password}
        )
        if r.status_code != 200:
            setup_fail(f"owner login returned HTTP {r.status_code}")
        body = r.json()
        if body.get("must_change_password"):
            r = client.post(
                base + "/api/auth/change-password",
                headers = {"Authorization": "Bearer " + body["access_token"]},
                json = {"current_password": password, "new_password": NEW_PASSWORD},
            )
            if r.status_code != 200:
                setup_fail(f"first-boot password change returned HTTP {r.status_code}")
            body = r.json()
            password = NEW_PASSWORD
            print("SETUP first-boot password change completed", flush = True)
    print("SETUP owner UI session login succeeded", flush = True)
    return {"Authorization": "Bearer " + body["access_token"]}, password


def read_bootstrap_password(home: Path, timeout_s: int = 90) -> str:
    deadline = time.time() + timeout_s
    path = home / "auth" / ".bootstrap_password"
    while time.time() < deadline:
        try:
            text = path.read_text(encoding = "utf-8").strip()
            if text:
                return text
        except OSError:
            pass
        time.sleep(1)
    setup_fail("no bootstrap password file in the install home")
    return ""


def short(response: httpx.Response) -> str:
    return f"HTTP {response.status_code} {response.text[:160]}"


def gate(stage: str) -> None:
    failed = [r["name"] for r in RESULTS if r["status"] == "FAIL"]
    if failed:
        print(
            f"RESULT FAIL at stage {stage}: {len(failed)} failed assertion(s); first: {failed[0]}",
            file = sys.stderr,
            flush = True,
        )
        write_results("fail")
        raise SystemExit(1)


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors = "backslashreplace")
    home = Path(os.environ["UNSLOTH_STUDIO_HOME"]).resolve()
    log_dir = Path(os.environ.get("STUDIO_ARTIFACT_DIR", "studio-live-artifacts")).resolve()
    log_dir.mkdir(parents = True, exist_ok = True)
    pages = log_dir / "pages"
    pages.mkdir(exist_ok = True)
    (pages / "index.html").write_text(
        "<!doctype html><title>cors probe page</title><p>third-party page</p>", encoding = "utf-8"
    )
    p1, p2 = free_port(3000), free_port(3001)
    if p1 == p2 or {p1, p2} & {80, 5173}:
        setup_fail("could not pick two page ports")
    serve_pages(pages, p1)
    serve_pages(pages, p2)
    o1, o2, o3 = f"http://localhost:{p1}", f"http://127.0.0.1:{p1}", f"http://localhost:{p2}"
    print(f"PAGES O1={o1} O2={o2} (other host) O3={o3} (other port)", flush = True)

    keys: dict = {"api_key": "", "session": ""}
    backend: Backend | None = None
    with sync_playwright() as playwright:
        browser = Browser(playwright, keys)
        try:
            # Phase 1: the Desktop launch, first boot.
            backend = Backend(home, log_dir, "desktop-default")
            session, password = login(backend.base, read_bootstrap_password(home))
            keys["session"] = session["Authorization"].split(" ", 1)[1]
            r = httpx.post(
                backend.base + "/api/auth/api-keys",
                headers = session,
                json = {"name": "cors-probe"},
                timeout = 60,
            )
            if r.status_code != 200 or not r.json().get("key"):
                setup_fail(f"API key creation returned HTTP {r.status_code}")
            keys["api_key"] = r.json()["key"]
            key_auth = {"Authorization": "Bearer " + keys["api_key"]}
            r = httpx.get(backend.base + "/v1/models", headers = key_auth, timeout = 60)
            if r.status_code != 200:
                setup_fail(f"/v1/models with the API key (no Origin) returned HTTP {r.status_code}")
            print("SETUP API key works without an Origin header (/v1/models 200)", flush = True)

            expect_blocked(
                browser,
                "A1 default: browser blocks cross-origin fetches (simple GET, GET+Authorization, POST JSON)",
                o1,
                backend.base,
            )
            tauri_ok(
                "H1 default: Tauri webview origins get Access-Control-Allow-Origin", backend.base
            )
            backend.stop()

            # Phase G: env vars alone (existing behaviour, also the allowed-path control for the base arm).
            backend = Backend(home, log_dir, "env-origins", {"UNSLOTH_CORS_ORIGINS": o1})
            expect_allowed(browser, "G1 env UNSLOTH_CORS_ORIGINS=O1: O1 allowed", o1, backend.base)
            expect_blocked(
                browser,
                "G2 env UNSLOTH_CORS_ORIGINS=O1: other port O3 still blocked",
                o3,
                backend.base,
            )
            tauri_ok("H2 env origins: Tauri webview origins still allowed", backend.base)
            backend.stop()
            backend = Backend(home, log_dir, "env-loopback", {"UNSLOTH_CORS_ALLOW_LOOPBACK": "1"})
            expect_allowed(
                browser, "G3 env UNSLOTH_CORS_ALLOW_LOOPBACK=1: O1 allowed", o1, backend.base
            )
            expect_allowed(
                browser,
                "G4 env UNSLOTH_CORS_ALLOW_LOOPBACK=1: other port O3 allowed",
                o3,
                backend.base,
            )
            tauri_ok("H3 env loopback: Tauri webview origins still allowed", backend.base)
            backend.stop()
            gate("env-controls")

            # Phase 2: the Desktop launch again, no env; everything below happens in this one process.
            backend = Backend(home, log_dir, "desktop-settings")
            session, password = login(backend.base, password)
            keys["session"] = session["Authorization"].split(" ", 1)[1]
            base, pid = backend.base, backend.proc.pid
            expect_blocked(
                browser, "A2 default after env runs: O1 blocked again without env", o1, base
            )

            r = httpx.get(base + ROUTE, headers = session, timeout = 60)
            body = r.json() if r.status_code == 200 else {}
            check(
                "B0 owner session GET /api/settings/cors-origins -> 200, restricted, O1 listed as recently blocked",
                r.status_code == 200
                and body.get("restricted") is True
                and body.get("allow_loopback") is False
                and o1 in [b.get("origin") for b in body.get("blocked", [])],
                short(r),
            )
            r = httpx.patch(
                base + ROUTE, headers = session, json = {"allow_loopback": True}, timeout = 60
            )
            check(
                "B1 owner session PATCH allow_loopback=true -> 200 allow_loopback true",
                r.status_code == 200 and r.json().get("allow_loopback") is True,
                short(r),
            )
            same = backend.alive() and backend.proc.pid == pid
            expect_allowed(
                browser,
                f"B2 loopback switch on, NO restart (same pid {pid}, alive={same}): O1 fetches succeed",
                o1,
                base,
            )
            check(
                "B3 backend was not restarted between the PATCH and the allowed fetches",
                same,
                f"pid={pid} launches={LAUNCHES}",
            )
            gate("B loopback switch on (the PR's core claim)")
            expect_allowed(browser, "B4 loopback switch on: other port O3 allowed", o3, base)
            expect_allowed(
                browser, "B5 loopback switch on: other loopback host O2 allowed", o2, base
            )
            tauri_ok("H4 loopback on: Tauri webview origins still allowed", base)

            r = httpx.patch(
                base + ROUTE, headers = session, json = {"allow_loopback": False}, timeout = 60
            )
            check(
                "C1 owner session PATCH allow_loopback=false -> 200 allow_loopback false",
                r.status_code == 200 and r.json().get("allow_loopback") is False,
                short(r),
            )
            expect_blocked(
                browser, "C2 loopback switch off, fresh browser context: O1 blocked again", o1, base
            )
            tauri_ok("H5 loopback off: Tauri webview origins still allowed", base)

            r = httpx.patch(base + ROUTE, headers = session, json = {"add": [o1]}, timeout = 60)
            check(
                "D1 owner session PATCH add=[O1] -> 200 origins == [O1]",
                r.status_code == 200 and r.json().get("origins") == [o1],
                short(r),
            )
            expect_allowed(browser, "D2 exact origin saved: O1 allowed", o1, base)
            expect_blocked(browser, "D3 exact origin saved: other port O3 still blocked", o3, base)
            expect_blocked(browser, "D4 exact origin saved: other host O2 still blocked", o2, base)
            tauri_ok("H6 exact origin saved: Tauri webview origins still allowed", base)

            # /mcp: observe and record only.
            r = httpx.put(
                base + "/api/settings/mcp-access",
                headers = session,
                json = {"enabled": True},
                timeout = 60,
            )
            observe(
                "I0 enable MCP via PUT /api/settings/mcp-access",
                f"HTTP {r.status_code} enabled={r.json().get('enabled') if r.status_code == 200 else None}",
            )
            init = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "cors-probe", "version": "1"},
                },
            }
            mcp_headers = {
                **key_auth,
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            }
            r = httpx.post(
                base + "/mcp/", headers = {**mcp_headers, "Origin": o1}, json = init, timeout = 60
            )
            observe(
                "I1 /mcp with the SAVED origin O1 + API key",
                f"HTTP {r.status_code} {r.text[:80]} refusal_matches={MCP_REFUSAL in r.text}",
            )
            r = httpx.post(base + "/mcp/", headers = mcp_headers, json = init, timeout = 60)
            observe("I2 /mcp with no Origin + API key (control)", f"HTTP {r.status_code}")
            r = httpx.post(
                base + "/mcp/",
                headers = {**mcp_headers, "Origin": TAURI_ORIGINS[0]},
                json = init,
                timeout = 60,
            )
            observe(
                "I3 /mcp with Origin http://tauri.localhost + API key (control)",
                f"HTTP {r.status_code}",
            )
            httpx.put(
                base + "/api/settings/mcp-access",
                headers = session,
                json = {"enabled": False},
                timeout = 60,
            )

            r = httpx.patch(base + ROUTE, headers = session, json = {"remove": [o1]}, timeout = 60)
            check(
                "D5 owner session PATCH remove=[O1] -> 200 origins == []",
                r.status_code == 200 and r.json().get("origins") == [],
                short(r),
            )
            expect_blocked(browser, "D6 exact origin removed: O1 blocked again", o1, base)

            r = httpx.patch(
                base + ROUTE, headers = key_auth, json = {"allow_loopback": True}, timeout = 60
            )
            check("F1 API key (not a UI session) PATCH -> 403", r.status_code == 403, short(r))
            r = httpx.get(base + ROUTE, headers = key_auth, timeout = 60)
            check("F2 API key GET -> 403", r.status_code == 403, short(r))
            r = httpx.patch(base + ROUTE, json = {"allow_loopback": True}, timeout = 60)
            check("F3 unauthenticated PATCH -> 401/403", r.status_code in (401, 403), short(r))
            for label, bad in (("F4", "*"), ("F5", "null"), ("F6", o1 + "/some/path")):
                r = httpx.patch(base + ROUTE, headers = session, json = {"add": [bad]}, timeout = 60)
                check(
                    f"{label} owner session PATCH add=[{bad!r}] rejected with 422",
                    r.status_code == 422,
                    short(r),
                )
            r = httpx.get(base + ROUTE, headers = session, timeout = 60)
            check(
                "F7 after the refused writes nothing is saved (origins == [], allow_loopback false)",
                r.status_code == 200
                and r.json().get("origins") == []
                and r.json().get("allow_loopback") is False,
                short(r),
            )
            expect_blocked(browser, "F8 after the refused writes: O1 still blocked", o1, base)
            r = httpx.put(base + ROUTE, headers = session, json = {"allow_loopback": True}, timeout = 60)
            observe(
                "F9 PUT /api/settings/cors-origins (the route is PATCH)", f"HTTP {r.status_code}"
            )

            # Persistence across a real restart.
            r = httpx.patch(base + ROUTE, headers = session, json = {"add": [o1]}, timeout = 60)
            check(
                "E1 owner session saves O1 before the restart",
                r.status_code == 200 and r.json().get("origins") == [o1],
                short(r),
            )
            backend.stop()
            backend = Backend(home, log_dir, "desktop-after-restart")
            check(
                "E2 backend really restarted (new process)",
                backend.proc.pid != pid,
                f"old pid={pid} new pid={backend.proc.pid}",
            )
            expect_allowed(
                browser,
                "E3 after restart, before any settings call: saved O1 still allowed",
                o1,
                backend.base,
            )
            expect_blocked(
                browser, "E4 after restart: other port O3 still blocked", o3, backend.base
            )
            session, password = login(backend.base, password)
            keys["session"] = session["Authorization"].split(" ", 1)[1]
            r = httpx.get(backend.base + ROUTE, headers = session, timeout = 60)
            check(
                "E5 after restart GET shows origins == [O1], allow_loopback false",
                r.status_code == 200
                and r.json().get("origins") == [o1]
                and r.json().get("allow_loopback") is False,
                short(r),
            )
            tauri_ok("H7 after restart: Tauri webview origins still allowed", backend.base)
            r = httpx.patch(
                backend.base + ROUTE,
                headers = session,
                json = {"remove": [o1], "allow_loopback": True},
                timeout = 60,
            )
            pid2 = backend.proc.pid
            backend.stop()
            backend = Backend(home, log_dir, "desktop-after-restart-2")
            expect_allowed(
                browser,
                f"E6 loopback switch saved, restarted again (pid {pid2} -> {backend.proc.pid}): O3 allowed",
                o3,
                backend.base,
            )
            backend.stop()
            backend = None
        finally:
            if backend is not None:
                try:
                    backend.stop()
                except SystemExit:
                    pass
            browser.close()

    gate("final")
    passed = sum(r["status"] == "PASS" for r in RESULTS)
    print(
        f"RESULT PASS: {passed} assertions passed, 0 failed, {LAUNCHES} backend launches",
        flush = True,
    )
    write_results("pass")


if __name__ == "__main__":
    main()
