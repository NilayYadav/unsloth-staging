"""End-to-end check of `unsloth start claude --app` against the real Claude Desktop (CI only)."""

import hashlib, json, os, re, signal, subprocess, sys, time, urllib.request
from pathlib import Path

OUT = Path(os.environ.get("E2E_OUT", "e2e-out")).resolve()
OUT.mkdir(parents=True, exist_ok=True)
MAC = sys.platform == "darwin"
WIN = os.name == "nt"
BASE = "http://127.0.0.1:8888"
UNSLOTH = os.environ["UNSLOTH_BIN"]
STUDIO_LOG = Path(os.environ["STUDIO_LOG"])
PROFILE = "00000000-0000-4000-8000-756e736c6f74"
ACME = "11111111-2222-4333-8444-555555555555"
RESULTS = {}
GATEWAYS = {}
KEY_IDS = {}
STEP = [0]


_run = subprocess.run


def run(cmd, **kw):
    kw.setdefault("timeout", 90)
    try:
        return _run(cmd, **kw)
    except subprocess.TimeoutExpired as e:
        log("TIMEOUT", cmd)
        return subprocess.CompletedProcess(cmd, 124, "", "timeout")


subprocess.run = run


def log(*a):
    print("[e2e]", re.sub(r"(?:sk-unsloth-|unsloth-claude-)[a-zA-Z0-9_-]+", "[redacted]", " ".join(map(str,a))), flush=True)


def result(flow, ok, detail=""):
    assert flow not in RESULTS or RESULTS[flow]["pass"], flow
    RESULTS[flow] = {"pass": bool(ok)}
    log(("PASS" if ok else "FAIL"), flow, detail if not ok else "")
    (OUT / "results.json").write_text(json.dumps(RESULTS, indent=2))


def shot(name):
    STEP[0] += 1
    path = OUT / f"{STEP[0]:02d}-{name}.png"
    if MAC:
        subprocess.run(["screencapture", "-x", str(path)])
    else:
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
            "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen;"
            "$i=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
            "$g=[System.Drawing.Graphics]::FromImage($i);"
            "$g.CopyFromScreen($b.Left,$b.Top,0,0,$i.Size);"
            f"$i.Save('{path}')"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps])
    log("screenshot", path.name, path.exists())


def roots():
    if not WIN and not MAC:
        from unsloth_cli.commands.start import _claude_app_root
        return [_claude_app_root()]
    if MAC:
        return [Path.home() / "Library" / "Application Support" / "Claude-3p"]
    local = Path(os.environ["LOCALAPPDATA"])
    return [local / "Claude-3p", *sorted(local.glob("Packages/Claude_*/LocalCache/Local/Claude-3p"))]


def snapshot():
    snap = {}
    for root in roots():
        lib = root / "configLibrary"
        if lib.is_dir():
            for f in sorted(lib.iterdir()):
                snap[str(f)] = (hashlib.sha256(f.read_bytes()).hexdigest(), oct(f.stat().st_mode & 0o777))
    return snap


def claude_pids():
    if not WIN and not MAC:
        from unsloth_cli.commands.start import _claude_app_pids
        return _claude_app_pids()
    if MAC:
        out = subprocess.run(["pgrep", "-x", "Claude"], capture_output=True, text=True).stdout
    else:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-Process claude -ErrorAction SilentlyContinue | ForEach-Object { \"$($_.Id) $($_.Path)\" }"],
            capture_output=True, text=True).stdout
        log("claude.exe processes:", out.strip().replace("\n", " | "))
        out = "\n".join(l.split()[0] for l in out.splitlines() if l.strip() and "claude-code" not in l.lower())
    return [int(p) for p in out.split() if p.isdigit()]


def quit_claude():
    if MAC:
        subprocess.run(["osascript", "-e", 'quit app id "com.anthropic.claudefordesktop"'])
    else:
        for pid in claude_pids():
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
    for _ in range(60):
        if not claude_pids():
            return True
        time.sleep(1)
    return False


def open_claude():
    if MAC:
        subprocess.run(["open", "-b", "com.anthropic.claudefordesktop"])
    else:
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        'Start-Process "shell:AppsFolder\\$((Get-AppxPackage -Name Claude).PackageFamilyName)!Claude"'])


def tray_quit(session):
    if not session.wait_for("system tray", 18) or session.wait(2):
        return
    log("Following CLI tray instructions")
    import ctypes
    from ctypes import wintypes as wt
    ui = ctypes.windll.user32
    ui.FindWindowW.restype=wt.HWND
    ui.GetForegroundWindow.restype=wt.HWND
    ui.SendMessageW.restype=ctypes.c_ssize_t
    ui.GetMenuItemCount.argtypes=[wt.HMENU]
    ui.GetMenuStringW.argtypes=[wt.HMENU,wt.UINT,wt.LPWSTR,ctypes.c_int,wt.UINT]
    def click_at(x,y,right=False):
        ui.SetCursorPos(x,y)
        time.sleep(0.35)
        for evt in ((8,16) if right else (2,4)):
            ui.mouse_event(evt,0,0,0,0)
        time.sleep(0.8)
    def press(v):
        ui.keybd_event(v,0,0,0)
        time.sleep(0.12)
        ui.keybd_event(v,0,2,0)
        time.sleep(0.15)
    def owner(h):
        pid=wt.DWORD()
        ui.GetWindowThreadProcessId(wt.HWND(h),ctypes.byref(pid))
        return pid.value
    pids = set(claude_pids())
    if not pids: return
    assert (ui.GetSystemMetrics(0),ui.GetSystemMetrics(1))==(1024,768)
    # This hosted VM puts the new application's icon first in overflow.
    # Check who owns the menu before invoking anything.
    for index,x in enumerate([766,766,766,806,806,726,726,846,846]):
        # Overflow may have stayed open from the previous successful Quit.
        # Escape closes both flyout and menu before clicking the chevron again.
        press(27)
        press(27)
        click_at(806,744)
        time.sleep(0.5)
        click_at(x,683,True)
        shot("tray-context")
        hwnd=ui.FindWindowW("#32768",None)
        pid=owner(hwnd) if hwnd else None
        active=owner(ui.GetForegroundWindow())
        labels=[]
        if hwnd:
            menu=ui.SendMessageW(wt.HWND(hwnd),0x01E1,0,0)
            for i in range(min(ui.GetMenuItemCount(menu),50)):
                buf=ctypes.create_unicode_buffer(120)
                ui.GetMenuStringW(menu,i,buf,120,0x400)
                labels.append(buf.value)
        log("Tray menu",x,pid,active,labels)
        if pid in pids or (not hwnd and active in pids):
            quit_index=next((i for i,v in enumerate(labels) if re.search("quit|exit",v,re.I)),None)
            if labels and quit_index is None:
                press(27)
                raise RuntimeError("Claude menu lacks a Quit item")
            press(35)  # End, then any additional steps up to the Quit entry
            if quit_index is not None:
                for _ in [t for t in labels[quit_index+1:] if t]: press(38)
            shot("tray-quit")
            press(13)
            press(27)
            press(27)
            if not session.wait(6) and claude_pids():
                shot("after-tray-quit")
            return
        press(27)
        press(27)
    raise RuntimeError("Cannot identify a menu owned by the test desktop process")


class Session:
    def __init__(self, name, *args):
        self.log = OUT / f"{name}.log"
        self.handle = open(self.log, "wb")
        cmd = [UNSLOTH, "start", "claude", *args]
        log("run", cmd)
        if WIN:
            self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=self.handle, stderr=subprocess.STDOUT,
                                         creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        else:
            import pty
            self.pid, self.fd = pty.fork()
            if self.pid == 0:
                signal.signal(signal.SIGINT, signal.SIG_DFL)
                os.execvp(cmd[0], cmd)
            self.proc = None
            import threading
            threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        while True:
            try:
                data = os.read(self.fd, 4096)
            except OSError:
                return
            if not data:
                return
            self.handle.write(data)
            self.handle.flush()

    def text(self):
        return self.log.read_bytes().decode("utf-8", "replace")

    def wait_for(self, pattern, timeout=600):
        end = time.time() + timeout
        while time.time() < end:
            if re.search(pattern, self.text()):
                return True
            if self.done():
                return bool(re.search(pattern, self.text()))
            time.sleep(1)
        return False

    def done(self):
        if WIN:
            return self.proc.poll() is not None
        if self.pid is None:
            return True
        pid, _ = os.waitpid(self.pid, os.WNOHANG)
        if pid:
            self.pid = None
        return self.pid is None

    def interrupt(self):
        if WIN:
            self.proc.send_signal(signal.CTRL_BREAK_EVENT)
            tray_quit(self)
        else:
            os.write(self.fd, b"\x03")

    def kill9(self):
        if WIN:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)])
        else:
            os.killpg(os.getpgid(self.pid), signal.SIGKILL)
            os.waitpid(self.pid, 0)  # a shell reaps its killed child; an unreaped zombie still looks alive
            self.pid = None

    def wait(self, timeout=300):
        end = time.time() + timeout
        while time.time() < end and not self.done():
            time.sleep(1)
        return self.done()


def key_status(key):
    req = urllib.request.Request(GATEWAYS[key]+"/v1/models", headers={"Authorization": f"Bearer {key}"})
    try:
        return urllib.request.urlopen(req, timeout=20).status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception as e:
        return str(e)


def win_click(rx, ry):
    ps = r'''
Add-Type @"
using System; using System.Runtime.InteropServices;
public class W { [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
[DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
[DllImport("user32.dll")] public static extern void mouse_event(int f, int x, int y, int d, int e);
public struct RECT { public int L, T, R, B; } }
"@
$p = Get-Process claude -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
if (-not $p) { Write-Host "no window"; exit 1 }
$h = $p.MainWindowHandle; [W]::ShowWindow($h, 3) | Out-Null; [W]::SetForegroundWindow($h) | Out-Null; Start-Sleep 1
$r = New-Object W+RECT; [W]::GetWindowRect($h, [ref]$r) | Out-Null
$x = [int]($r.L + (($r.R - $r.L) * RX)); $y = [int]($r.T + (($r.B - $r.T) * RY))
Write-Host "window $($r.L),$($r.T),$($r.R),$($r.B) click $x,$y"
[W]::SetCursorPos($x, $y) | Out-Null; [W]::mouse_event(2,0,0,0,0); [W]::mouse_event(4,0,0,0,0)
'''.replace("RX", str(rx)).replace("RY", str(ry))
    log(subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.strip())


def win_type(text):
    ps = ("$w = New-Object -ComObject WScript.Shell; Start-Sleep 1; "
          f"$w.SendKeys('{text}'); Start-Sleep 1; $w.SendKeys('{{ENTER}}')")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps])


def mac_window():
    out = subprocess.run(["osascript", "-e",
                          'tell application "System Events" to tell process "Claude" to get {position, size} of window 1'],
                         capture_output=True, text=True)
    log("mac window:", out.stdout.strip(), out.stderr.strip())
    nums = [int(n) for n in re.findall(r"-?\d+", out.stdout)]
    return nums if len(nums) == 4 else None


def mac_click(rx, ry):
    subprocess.run(["osascript", "-e", 'tell application id "com.anthropic.claudefordesktop" to activate'])
    time.sleep(1)
    w = mac_window()
    if not w:
        return
    x, y = int(w[0] + w[2] * rx), int(w[1] + w[3] * ry)
    out = subprocess.run(["cliclick", f"c:{x},{y}"], capture_output=True, text=True)
    log("cliclick", x, y, out.returncode, out.stderr.strip())


def mac_type(text):
    out = subprocess.run(["osascript", "-e", f'tell application "System Events" to keystroke "{text}"', "-e",
                          'tell application "System Events" to key code 36'], capture_output=True, text=True)
    log("keystroke", out.returncode, out.stderr.strip())


def click(rx, ry):
    (mac_click if MAC else win_click)(rx, ry)


def type_text(text):
    (mac_type if MAC else win_type)(text)


def closed_and_revoked(key):
    try:
        urllib.request.urlopen(GATEWAYS[key]+"/v1/models", timeout=5)
        return False
    except urllib.error.URLError as exc:
        if not isinstance(exc.reason,ConnectionRefusedError):
            return False
    import studio.backend.core
    from studio.backend.auth import storage
    row=storage.get_connection().execute("SELECT is_active FROM api_keys WHERE id=?",(KEY_IDS[key],)).fetchone()
    return row is not None and row[0] == 0


def active_requests(key):
    from unsloth_cli._inference import _studio_token
    key=_studio_token()
    req = urllib.request.Request(f"{BASE}/api/inference/monitor", headers={"Authorization": f"Bearer {key}"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=20)).get("active_requests", 0)
    except Exception as e:
        log("monitor", e)
        return -1


def messages_count():
    return len(re.findall(r'"path": "/v1/messages", "status_code": 200', STUDIO_LOG.read_text(errors="replace")))


def capture_profile(session, lib, previous=None):
    # Capture what Unsloth wrote at the point where it selected the profile.
    # Desktop may rewrite either file after it starts.
    deadline=time.time()+180
    while time.time()<deadline:
        try:
            meta=json.loads((lib/"_meta.json").read_text())
            profile=json.loads((lib/f"{PROFILE}.json").read_text())
            if meta.get("appliedId")==PROFILE and profile.get("inferenceGatewayApiKey","").startswith("unsloth-claude-") and profile["inferenceGatewayApiKey"]!=previous:
                key=profile["inferenceGatewayApiKey"]
                address=profile["inferenceGatewayBaseUrl"]
                assert address!=BASE and re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]+",address)
                GATEWAYS[key]=address
                KEY_IDS[key]=json.loads((lib.parent/".unsloth.json").read_text())["key_id"]
                assert KEY_IDS[key]
                return meta,profile
        except (OSError,ValueError):
            pass
        if session.done(): break
        time.sleep(0.04)
    log("No atomic profile observed", session.text()[-700:])
    raise RuntimeError("No matching gateway config")

def inspect_profile(lib,meta,prof):
    now=json.loads((lib/f"{PROFILE}.json").read_text())
    current=json.loads((lib/"_meta.json").read_text())
    log("During launch: changed profile fields", [k for k in set(now)|set(prof) if now.get(k)!=prof.get(k)])
    log("During launch: changed metadata fields", [k for k in set(current)|set(meta) if current.get(k)!=meta.get(k)])
    log("Profile still selected",current.get("appliedId")==PROFILE, "previous entry present",any(e["id"]==ACME for e in current["entries"]))
    result("After launch Unsloth remains selected", current.get("appliedId")==PROFILE)
    result("After launch gateway and alias match", now.get("inferenceGatewayBaseUrl")==GATEWAYS[prof["inferenceGatewayApiKey"]] and now.get("inferenceModels",[{}])[0].get("name")==prof["inferenceModels"][0]["name"])

def api(path="",payload=None,expected=200):
    from unsloth_cli._inference import _studio_token
    req=urllib.request.Request(BASE+"/api/settings/claude-desktop"+path,data=json.dumps(payload).encode() if payload is not None else None,headers={"Authorization":"Bearer "+_studio_token(),"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req,timeout=120) as r:
            assert r.status==expected,r.status
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code!=expected:
            log("Error",e.code,e.read()[:180])
            raise
        return {}

def linux_chat():
    def screenshot(name):
        subprocess.run(["scrot",str(OUT/(name+".png"))],check=True)
    screenshot("linux-started")
    mainlog=roots()[0]/"logs"/"main.log"
    raw=mainlog.read_text(errors="replace")
    result("Linux app discovered the local model", "3P mode active" in raw and "Model discovery: 1 found" in raw)
    # First launch can have a Continue button. Use the same positions as the interactive tests.
    time.sleep(8)
    subprocess.run(["xdotool","mousemove","550","452","click","1"])
    time.sleep(7)
    screenshot("linux-ready")
    n0=messages_count()
    subprocess.run(["xdotool","mousemove","570","415","click","1"])
    subprocess.run(["xdotool","type","--delay","28","What is the capital of France? Reply with one word. Do not use any tools."])
    time.sleep(1)
    subprocess.run(["xdotool","key","Return"])
    time.sleep(14)
    screenshot("linux-sent")
    for _ in range(120):
        time.sleep(6)
        if "Session initialization failed" in mainlog.read_text(errors="replace"): break
        if messages_count()>n0 and active_requests(None)==0: break
    time.sleep(10)
    screenshot("linux-reply")
    result("Linux Desktop called Studio messages",messages_count()>n0)
    result("Claude Code started", "Session initialization failed" not in mainlog.read_text(errors="replace"))


def studio_test(lib,before):
    from unsloth_cli.commands.start import _agents_config_root
    current=api()
    result("Studio found installed local desktop", all(current[k] for k in ("installed","supported","local")) and bool(current["model"]))
    try:
        state=api("/connect",{"restart":True})
    except Exception:
        if MAC or WIN: shot("connect-error")
        log("pids after failed connect", claude_pids())
        raise
    status=state['claude']
    result("Studio launched Claude Desktop", state['status']=='connected' and status['connected'] and status['running'])
    time.sleep(20)
    if WIN or MAC: shot("studio-desktop")
    else: linux_chat()
    config=json.loads((lib/"_meta.json").read_text())
    profile=json.loads((lib/(config["appliedId"]+".json")).read_text())
    record=_agents_config_root()/"app"/"claude-desktop.json"
    journal=json.loads(record.read_text())
    written=next(item["wrote"] for item in journal["files"].values() if "inferenceGatewayApiKey" in item.get("wrote",{}))
    key=written["inferenceGatewayApiKey"]
    assert key.startswith("unsloth-claude-") and profile["inferenceGatewayBaseUrl"]==written["inferenceGatewayBaseUrl"]
    log("Desktop changed profile fields", [k for k in written if profile.get(k)!=written[k]], "new fields",list(profile.keys()-written.keys()))
    GATEWAYS[key]=profile["inferenceGatewayBaseUrl"]
    KEY_IDS[key]=journal['key_id']
    result("Studio recovery omits Studio credential", "key" not in journal and journal['owner']['kind']=='studio')
    result("Studio profile active with model discovery", bool(claude_pids()) and config['appliedId']=="00000000-0000-4000-8000-00000000051a" and profile.get('modelDiscoveryEnabled') is True and not profile.get("autoModeEnabled") and not profile.get("coworkEgressAllowedHosts"))
    def call(path,payload=None):
        req=urllib.request.Request(GATEWAYS[key]+path,headers={"Authorization":"Bearer "+key,"anthropic-version":"2023-06-01","Content-Type":"application/json"},data=json.dumps(payload).encode() if payload else None)
        with urllib.request.urlopen(req,timeout=140) as r:
            return json.load(r)
    models=call("/v1/models")
    result("Studio gateway advertises model",bool(models['first_id']))
    reply=call("/v1/messages",{"model":models["first_id"],"max_tokens":12,"messages":[{"role":"user","content":"Reply with OK."}]})
    result("Studio gateway completed local model request",reply['type']=='message' and bool(reply.get("content")))
    other=subprocess.run([UNSLOTH,"start","claude","--app"], capture_output=True,text=True,timeout=60,stdin=subprocess.DEVNULL)
    result("CLI refused during Studio session", other.returncode==1 and "Another" in other.stdout+other.stderr)
    if WIN:
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            disc=pool.submit(api,"/disconnect",{})
            class Pending:
                def wait_for(self,*args): return True
                def wait(self,n): return bool(concurrent.futures.wait([disc],timeout=n).done)
            if not Pending().wait(4) and claude_pids():
                tray_quit(Pending())
            closed=disc.result()
    else:
        closed=api("/disconnect",{})
    result("Studio disconnected and quit app", not closed["claude"]["connected"] and not claude_pids())
    result("Studio byte-exact profile restore",snapshot()==before and not record.exists(),list(snapshot().keys()))
    if snapshot()!=before:
        for p in lib.glob("*.json"): log("Keys remaining",p.name,list(json.loads(p.read_text()).keys()))
    result("Studio gateway stopped and key revoked",closed_and_revoked(key))


def main():
    log("roots", roots())
    # User's own saved gateway profile, so the restore is checked byte for byte.
    lib = roots()[0] / "configLibrary"
    lib.mkdir(parents=True, exist_ok=True)
    (lib / f"{ACME}.json").write_text(json.dumps({"inferenceProvider": "gateway",
                                                  "inferenceGatewayBaseUrl": "https://gateway.acme.example"}, indent=2) + "\n")
    (lib / "_meta.json").write_text('{\n  "appliedId": "%s",\n  "entries": [{"id": "%s", "name": "Acme"}]\n}\n' % (ACME, ACME))
    before = snapshot()
    (OUT / "before.json").write_text(json.dumps(before, indent=2))
    if not MAC and not WIN:
        studio_test(lib,before)
        if not all(item["pass"] for item in RESULTS.values()): raise RuntimeError("Linux check failed")
        return
    quit_claude()

    # Check idle shutdown separately from the interactive chat.
    idle_session = Session("idle", "--app")
    _,idle_profile = capture_profile(idle_session,lib)
    assert idle_session.wait_for("Opened Claude Desktop", 60), idle_session.text()[-450:]
    time.sleep(20)
    idle_session.interrupt()
    assert idle_session.wait(140)
    result("Idle shutdown closed the app", not claude_pids() and "Switched Claude Desktop back" in idle_session.text(), idle_session.text()[-500:])
    result("Idle shutdown restored original settings",snapshot()==before)
    result("Idle shutdown revoked key",closed_and_revoked(idle_profile["inferenceGatewayApiKey"]))
    if claude_pids():
        shot("idle-failed")
        raise RuntimeError("Idle shutdown refused")
    # 1. switch
    s = Session("run1-app", "--app")
    meta,prof=capture_profile(s,lib)
    ok = s.wait_for(r"Opened Claude Desktop", 300)
    if WIN: inspect_profile(lib,meta,prof)
    log("Written: selected",meta.get("appliedId")==PROFILE,"names",[e["name"] for e in meta["entries"]],"url matches",prof.get("inferenceGatewayBaseUrl")==GATEWAYS[prof["inferenceGatewayApiKey"]],"discovery",prof.get("modelDiscoveryEnabled"),"alias length",len(prof.get("inferenceModels",[{}])[0].get("name","")))
    key = prof.get("inferenceGatewayApiKey", "")
    written = (ok and meta.get("appliedId") == PROFILE and [e.get("name") for e in meta.get("entries", [])] == ["Acme", "Unsloth"]
               and prof.get("inferenceGatewayBaseUrl") == GATEWAYS[key] and re.fullmatch(r"claude-unsloth-[a-f0-9]{32}", prof.get("inferenceModels", [{}])[0].get("name",""))
               and prof.get("modelDiscoveryEnabled") is False and key.startswith("unsloth-claude-"))
    (OUT / "written-profile.json").write_text(json.dumps({**prof, "inferenceGatewayApiKey": key[:14] + "..."}, indent=2))
    (OUT / "written-meta.json").write_text(json.dumps(meta, indent=2))
    result("config written as designed", written, s.text()[-1500:])
    if not written:
        raise RuntimeError("Missing or invalid gateway profile")
    record = lib.parent / ".unsloth.json"
    result("Recovery file excludes the temporary API key", record.exists() and key not in record.read_text())
    duplicate = subprocess.run([UNSLOTH,"start","claude","--app"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    api("/connect",{},expected=409)
    result("Studio refused during CLI session",api()["held_by"]=="cli")
    result("Competing CLI refused", duplicate.returncode == 1 and "Another" in duplicate.stdout + duplicate.stderr)
    launched = False
    for _ in range(90):
        if claude_pids():
            launched = True
            break
        time.sleep(1)
    time.sleep(25)
    inspect_profile(lib,meta,prof)
    shot("claude-launched-by-unsloth")
    result("Claude Desktop launched", launched)
    try:
        urllib.request.urlopen(urllib.request.Request(BASE+"/api/inference/loaded-models",headers={"Authorization":"Bearer "+key}),timeout=10)
        result("Studio rejects gateway token",False)
    except urllib.error.HTTPError as error:
        result("Studio rejects gateway token",error.code in (401,403),error.code)
    result("key works while on", key_status(key) == 200, key_status(key))

    # 2. chat
    n0 = messages_count()
    click(0.5, 0.58)
    time.sleep(12)
    shot("after-continue")
    click(0.6, 0.525)
    time.sleep(2)
    type_text("Reply with just the word Paris. Do not call tools or ask follow up questions.")
    time.sleep(10)
    shot("message-sent")
    end = time.time() + 1350
    idle = 0
    while time.time() < end and idle < 5:
        time.sleep(8)
        idle = idle + 1 if messages_count() >= n0 + 1 and active_requests(key) == 0 else 0
        if s.done():
            raise RuntimeError("CLI stopped during inference: " + s.text()[-650:])
        if int(time.time()) % 120 < 8:
            log("messages with HTTP 200", messages_count()-n0, "active",active_requests(key))
            shot("waiting")
    time.sleep(10)
    shot("reply")
    logs = [r / "logs" / "main.log" for r in roots()] + [Path.home() / "Library" / "Logs" / "Claude-3p" / "main.log"]
    main_log = next((p for p in logs if p.exists()), None)
    if main_log is None:
        main_log = next((p for r in roots() for p in r.glob("[Ll]ogs/main.log")), None)
    alias = bool(main_log) and prof["inferenceModels"][0]["name"] in main_log.read_text(errors="replace")
    if main_log:
        (OUT / "claude-main.log").write_text(main_log.read_text(errors="replace"))
    result("Claude Desktop sent /v1/messages to Unsloth", messages_count() > n0, f"{messages_count() - n0} new 200s; alias in Claude log: {alias}")
    result("Claude Desktop used the claude-unsloth alias", alias)

    # 3. stop (Ctrl+C on macOS pty, Ctrl+Break on Windows)
    if WIN and active_requests(key)>0:
        log("A generation is still active, click the Stop control in the runner test chat")
        click(0.943, 0.905)
        time.sleep(10)
        shot("after-stop-generation")
    log("Active requests before quitting",active_requests(key))
    s.interrupt()
    if WIN and not s.wait(8):
        shot("windows-quit-pending")
        log("Windows pending",subprocess.run(["powershell","-NoProfile","-Command","Get-Process Claude -ErrorAction SilentlyContinue | Select-Object Id,MainWindowHandle,MainWindowTitle,Responding | Format-Table"],capture_output=True,text=True).stdout)

    if MAC and not s.wait(5):
        # The runner has a single synthetic session. The user must confirm to quit
        # while Desktop is asking a follow-up question. Do not automate this in Unsloth.
        shot("confirm-quit")
        script = """
tell application "System Events"
  tell process "Claude"
    repeat with win in windows
      try
        if exists button "Quit anyway" of win then
          click button "Quit anyway" of win
          return "Confirmed active chat dialog"
        end if
        repeat with elem in (entire contents of win)
          try
            if (role of elem as text) is "AXButton" and (name of elem as text) is "Quit anyway" then
              perform action "AXPress" of elem
              return "Confirmed embedded active chat dialog"
            end if
          end try
        end repeat
      end try
    end repeat
  end tell
end tell
"""
        answer=subprocess.run(["osascript","-e",script],timeout=10,capture_output=True,text=True)
        log("Quit confirmation",answer.returncode,answer.stdout,answer.stderr)
        if not s.wait(5) and claude_pids():
            # Same 1024x768 hosted macOS desktop as the prior confirmation screenshot.
            shot("confirm-quit-retry")
            subprocess.run(["cliclick","c:512,422"])
    s.wait(150)
    time.sleep(3)
    result("stop: switched back message", "Switched Claude Desktop back" in s.text(), s.text()[-600:])
    result("stop: Claude quit", not claude_pids())
    after = snapshot()
    result("stop: byte-exact restore", after == before, json.dumps({"before": before, "after": after}))
    result("stop: key revoked", closed_and_revoked(key), key_status(key))
    shot("after-stop")

    # 4. kill -9 then plain start leaves Claude alone, then --app recovers
    if claude_pids():
        raise RuntimeError("The first app never exited, so refuse to report any recovery checks")
    s2 = Session("run2-app-killed", "--app")
    _,prof2=capture_profile(s2,lib)
    assert s2.wait_for(r"Opened Claude Desktop", 60), s2.text()[-450:]
    time.sleep(18)
    key2 = prof2["inferenceGatewayApiKey"]
    s2.kill9()
    time.sleep(3)
    stale = snapshot()
    pids = claude_pids()
    result("kill -9: Unsloth profile left behind", f"{lib / (PROFILE + '.json')}" in stale and bool(pids), pids)
    plain = subprocess.run([UNSLOTH, "start", "claude", "--no-launch"], capture_output=True, text=True, timeout=600)
    (OUT / "run3-plain.log").write_text(plain.stdout + plain.stderr)
    result("plain start claude leaves Claude Desktop alone", plain.returncode == 0 and claude_pids() == pids and snapshot() == stale,
           f"rc={plain.returncode} pids {pids} -> {claude_pids()}")
    busy = subprocess.run([UNSLOTH, "start", "claude", "--app"], capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    (OUT / "run4-app-while-open.log").write_text(busy.stdout + busy.stderr)
    result("--app without a terminal refuses while Claude is open", busy.returncode == 1 and "Quit it and re-run" in busy.stdout + busy.stderr
           and snapshot() == stale and claude_pids() == pids, busy.stdout + busy.stderr)
    assert quit_claude(), "Desktop still running before recovery"
    s3 = Session("run5-app-recover", "--app")
    _,prof3=capture_profile(s3,lib,key2)
    rec = s3.wait_for(r"Opened Claude Desktop", 300)
    result("--app recovers the killed session", rec and "did not exit cleanly" in s3.text(), s3.text()[-1200:])
    result("recovery revoked the killed session's key", closed_and_revoked(key2), key_status(key2))
    time.sleep(21)
    shot("relaunched-after-recovery")
    result("Model name rotated", prof3["inferenceModels"][0]["name"] != prof["inferenceModels"][0]["name"])
    s3.interrupt()
    s3.wait(240)
    time.sleep(3)
    result("final: byte-exact restore", snapshot() == before, json.dumps(snapshot()))
    result("final: key revoked", closed_and_revoked(prof3["inferenceGatewayApiKey"]))
    result("final: Claude quit", not claude_pids())
    result("Recovery record removed", not record.exists())
    open_claude()
    time.sleep(21)
    result("Reopened with original library", bool(claude_pids()) and snapshot()==before)
    shot("claude-reopened-normal")
    quit_claude()
    studio_test(lib,before)
    log(json.dumps(RESULTS, indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["--first-launch"]:
        open_claude()
        time.sleep(21)
        shot("first-launch")
        log("claude pids", claude_pids())
        sys.exit(0)
    try:
        main()
    finally:
        (OUT / "results.json").write_text(json.dumps(RESULTS, indent=2))
