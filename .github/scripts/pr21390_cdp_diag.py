#!/usr/bin/env python3
# Temporary harness diagnostics: which mechanism makes this WebView2 expose DevTools.
import json, os, socket, subprocess, sys, time, urllib.request, zipfile, io, glob
from pathlib import Path
import psutil

EXE = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
OUT.mkdir(parents = True, exist_ok = True)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def browsers():
    out = []
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if p.info["name"] == "msedgewebview2.exe" and "--type=" not in " ".join(
                p.info["cmdline"] or []
            ):
                out.append((p.info["pid"], " ".join(p.info["cmdline"] or [])))
        except Exception:
            pass
    return out


def cdp(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout = 2) as r:
            return json.loads(r.read()).get("Browser")
    except Exception as e:
        return None


def killall():
    for name in ("unsloth-studio.exe", "msedgewebview2.exe", "msedgedriver.exe"):
        subprocess.run(
            ["taskkill", "/IM", name, "/T", "/F"],
            stdout = subprocess.DEVNULL,
            stderr = subprocess.DEVNULL,
        )
    for p in psutil.process_iter(["pid", "cmdline"]):
        try:
            if "--api-only" in (p.info["cmdline"] or []):
                p.kill()
        except Exception:
            pass
    time.sleep(4)


def reg(hive, name, value):
    key = hive + r"\Software\Policies\Microsoft\Edge\WebView2\AdditionalBrowserArguments"
    r = subprocess.run(
        ["reg", "add", key, "/v", name, "/t", "REG_SZ", "/d", value, "/f"],
        capture_output = True,
        text = True,
    )
    print(
        "reg add", hive, name, "rc", r.returncode, (r.stdout + r.stderr).strip()[:120], flush = True
    )


def regdel(hive):
    subprocess.run(
        [
            "reg",
            "delete",
            hive + r"\Software\Policies\Microsoft\Edge\WebView2\AdditionalBrowserArguments",
            "/f",
        ],
        capture_output = True,
    )


def run(
    label,
    env_args = None,
    extra_env = None,
    argv = (),
):
    port = free_port()
    env = os.environ.copy()
    env.pop("UNSLOTH_STUDIO_HOME", None)
    if env_args:
        env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = env_args.replace("PORT", str(port))
    env.update(extra_env or {})
    log = open(OUT / f"diag-{label}.log", "wb")
    p = subprocess.Popen(
        [str(EXE), *[a.replace("PORT", str(port)) for a in argv]],
        cwd = str(Path.home()),
        env = env,
        stdin = subprocess.DEVNULL,
        stdout = log,
        stderr = subprocess.STDOUT,
    )
    seen = None
    ok = None
    for _ in range(45):
        time.sleep(1)
        b = browsers()
        if b and not seen:
            seen = b
        ok = cdp(port)
        if ok:
            break
    try:
        app_env = psutil.Process(p.pid).environ().get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS")
    except Exception as e:
        app_env = f"<{e}>"
    print(
        f"=== {label}: port={port} cdp={ok} app_alive={p.poll() is None} app_env_var={app_env!r}",
        flush = True,
    )
    for pid, cmd in seen or []:
        print(f"    browser {pid}: {cmd[:700]}", flush = True)
    for root in (os.environ.get("LOCALAPPDATA", ""),):
        for f in glob.glob(root + r"\ai.unsloth.studio\**\DevToolsActivePort", recursive = True):
            print("    DevToolsActivePort:", f, open(f).read().split()[:1], flush = True)
    if label == "T0-shot":
        try:
            from PIL import ImageGrab
            ImageGrab.grab().save(str(OUT / "diag-os-desktop.png"))
            print("    os screenshot saved", flush = True)
        except Exception as e:
            print("    os screenshot failed:", e, flush = True)
    killall()
    return ok


killall()
print("python", sys.version.split()[0], "session", os.environ.get("SESSIONNAME"), flush = True)
r = subprocess.run(
    [
        "reg",
        "query",
        r"HKLM\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
        "/v",
        "pv",
    ],
    capture_output = True,
    text = True,
)
print("webview2 runtime:", r.stdout.strip().splitlines()[-1:], flush = True)
print("EdgeWebDriver env:", os.environ.get("EdgeWebDriver"), flush = True)
drv = Path(os.environ.get("EdgeWebDriver", "")) / "msedgedriver.exe"
if drv.is_file():
    print(
        subprocess.run([str(drv), "--version"], capture_output = True, text = True).stdout.strip(),
        flush = True,
    )

run("T0-shot", "--remote-debugging-port=PORT")
run("T1-env-allow-origins", "--remote-debugging-port=PORT --remote-allow-origins=*")
run("T2-env-probe-switch", "--remote-debugging-port=PORT --unsloth-probe-marker=1 --enable-logging")
reg("HKLM", "unsloth-studio.exe", "--remote-debugging-port=9333")
r3 = None
port_fixed = 9333
p = None


def run_fixed(label):
    env = os.environ.copy()
    env.pop("UNSLOTH_STUDIO_HOME", None)
    log = open(OUT / f"diag-{label}.log", "wb")
    p = subprocess.Popen(
        [str(EXE)],
        cwd = str(Path.home()),
        env = env,
        stdin = subprocess.DEVNULL,
        stdout = log,
        stderr = subprocess.STDOUT,
    )
    ok = None
    seen = None
    for _ in range(45):
        time.sleep(1)
        seen = seen or browsers()
        ok = cdp(port_fixed)
        if ok:
            break
    print(f"=== {label}: cdp={ok}", flush = True)
    for pid, cmd in seen or []:
        print(f"    browser {pid}: {cmd[:700]}", flush = True)
    killall()


run_fixed("T3-HKLM-policy-exe")
reg("HKLM", "*", "--remote-debugging-port=9333")
run_fixed("T4-HKLM-policy-star")
regdel("HKLM")
regdel("HKCU")

# T5: msedgedriver in WebView2 mode (what tauri-driver does)
if drv.is_file():
    dport = free_port()
    dlog = open(OUT / "diag-msedgedriver.log", "wb")
    d = subprocess.Popen(
        [str(drv), f"--port={dport}", "--verbose"], stdout = dlog, stderr = subprocess.STDOUT
    )
    time.sleep(3)
    caps = {
        "capabilities": {
            "alwaysMatch": {
                "browserName": "webview2",
                "ms:edgeChromium": True,
                "ms:edgeOptions": {"binary": str(EXE), "args": [], "webviewOptions": {}},
            }
        }
    }
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{dport}/session",
            data = json.dumps(caps).encode(),
            headers = {"Content-Type": "application/json"},
            method = "POST",
        )
        with urllib.request.urlopen(req, timeout = 120) as resp:
            v = json.loads(resp.read())["value"]
        c = v.get("capabilities", {})
        print(
            "=== T5-msedgedriver: session ok; browserVersion",
            c.get("browserVersion"),
            "edgeOptions",
            json.dumps(c.get("ms:edgeOptions"))[:300],
            flush = True,
        )
    except Exception as e:
        body = e.read()[:600] if hasattr(e, "read") else b""
        print("=== T5-msedgedriver: session FAILED", e, body, flush = True)
    for pid, cmd in browsers():
        print(f"    browser {pid}: {cmd[:900]}", flush = True)
    for pr in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if pr.info["name"] == "unsloth-studio.exe":
                print(
                    "    app cmdline:",
                    pr.info["cmdline"],
                    "env:",
                    pr.environ().get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"),
                    flush = True,
                )
        except Exception as e:
            print("    app inspect failed", e, flush = True)
    d.kill()
    killall()
    try:
        print(
            "    driver log tail:",
            "\n".join(
                open(OUT / "diag-msedgedriver.log", errors = "replace").read().splitlines()[-25:]
            )[:3000],
            flush = True,
        )
    except Exception:
        pass
print("DIAG done", flush = True)
