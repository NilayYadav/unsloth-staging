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
    print("[e2e]", re.sub(r"sk-unsloth-[a-zA-Z0-9_-]+", "[redacted]", " ".join(map(str,a))), flush=True)


def result(flow, ok, detail=""):
    assert flow not in RESULTS or RESULTS[flow]["pass"], flow
    RESULTS[flow] = {"pass": bool(ok), "detail": str(detail)[:2000]}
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
    log("Following the CLI tray instruction on the isolated Windows runner")
    ps=r"""
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,System.Windows.Forms
Add-Type @"
using System; using System.Runtime.InteropServices;
public class MouseActions {
 [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
 [DllImport("user32.dll")] public static extern void mouse_event(int f,int x,int y,int d,int e);
}
"@
function Click-Point($x,$y,$right=$false){
  [void][MouseActions]::SetCursorPos($x,$y)
  Start-Sleep -Milliseconds 250
  if ($right) { $down=8;$up=16 } else { $down=2;$up=4 }
  [MouseActions]::mouse_event($down,0,0,0,0)
  [MouseActions]::mouse_event($up,0,0,0,0)
  Start-Sleep -Seconds 1
}
function Find-TrayControl($pattern) {
  $root=[System.Windows.Automation.AutomationElement]::RootElement
  $all=[System.Windows.Automation.Condition]::TrueCondition
  $children=$root.FindAll([System.Windows.Automation.TreeScope]::Children,$all)
  foreach ($win in $children) {
    $cls=$win.Current.ClassName
    if ($cls -notmatch 'Tray|Overflow|Xaml|Popup|#32768|Chrome_Widget|Notification|Explorer') { continue }
    foreach ($item in $win.FindAll([System.Windows.Automation.TreeScope]::Descendants,$all)) {
      $name=$item.Current.Name
      $rect=$item.Current.BoundingRectangle
      if ($name -match $pattern -and !$item.Current.IsOffscreen -and $rect.Width -gt 0 -and $rect.Width -lt 600 -and $rect.Height -lt 140) {
        Write-Host "Matched $cls : $name at $rect"
        return $rect
      }
    }
  }
}
function Click-Control($rect,$right=$false) {
  Click-Point ([int]($rect.X+$rect.Width/2)) ([int]($rect.Y+$rect.Height/2)) $right
}
$icon=Find-TrayControl '^Claude( Desktop)?($| )'
if (!$icon) {
  $hidden=Find-TrayControl 'Show hidden icons|Show hidden|overflow'
  if ($hidden) { Click-Control $hidden } else { Click-Point 811 744 }
  $icon=Find-TrayControl '^Claude( Desktop)?($| )'
}
if (!$icon) {Write-Host 'No Claude tray item found'; exit 2}
Click-Control $icon $true
$quit=Find-TrayControl '^(Quit|Exit)( Claude)?($| )'
if ($quit) { Click-Control $quit } else {
  Write-Host "Use last menu item of the test app tray menu"
  [System.Windows.Forms.SendKeys]::SendWait("{END}")
  Start-Sleep -Milliseconds 300
  [System.Windows.Forms.SendKeys]::SendWait("{ENTER}")
}
"""
    result_ps=subprocess.run(["powershell","-NoProfile","-Command",ps],text=True,capture_output=True,timeout=28)
    log("Tray UI",result_ps.returncode,result_ps.stdout[:500],result_ps.stderr[:250])
    if not session.wait(6) and claude_pids():
        shot("tray-pending")
        if result_ps.returncode!=0:
            # Fallback on the hosted taskbar: the test VM has one newly installed
            # application in overflow. Use the captured screen to locate its orange icon.
            import ctypes
            from ctypes import wintypes
            user=ctypes.windll.user32
            dc=user.GetDC(0)
            matches=[]
            for y in range(500,720,2):
                for x in range(620,1022,2):
                    color=ctypes.windll.gdi32.GetPixel(dc,x,y)
                    r,g,b=color&255,(color>>8)&255,(color>>16)&255
                    if 185<=r<=240 and 75<=g<=150 and 40<=b<=110 and r>g+60 and g>b+12:
                        matches.append((x,y))
            user.ReleaseDC(0,dc)
            log("Orange pixels",len(matches))
            if 4<=len(matches)<=180:
                x,y=matches[len(matches)//2]
                user.SetCursorPos(x,y)
                time.sleep(0.5)
                for z in (8,16): user.mouse_event(z,0,0,0,0)
                time.sleep(1)
                shot("tray-menu")
                subprocess.run(["powershell","-NoProfile","-Command","(New-Object -ComObject WScript.Shell).SendKeys('{END}{ENTER}')"])
        if not session.wait(6):
            shot("tray-still-open")
            log("Manual quit still pending")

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
    req = urllib.request.Request(f"{BASE}/v1/models", headers={"Authorization": f"Bearer {key}"})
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


def active_requests(key):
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
            if meta.get("appliedId")==PROFILE and profile.get("inferenceGatewayApiKey","").startswith("sk-unsloth-") and profile["inferenceGatewayApiKey"]!=previous:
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
    result("After launch gateway and alias match", now.get("inferenceGatewayBaseUrl")==BASE and now.get("inferenceModels",[{}])[0].get("name")==prof["inferenceModels"][0]["name"])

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
    result("Idle shutdown revoked key",key_status(idle_profile["inferenceGatewayApiKey"])==401)
    if claude_pids():
        shot("idle-failed")
        raise RuntimeError("Idle shutdown refused")
    # 1. switch
    s = Session("run1-app", "--app")
    meta,prof=capture_profile(s,lib)
    ok = s.wait_for(r"Opened Claude Desktop", 300)
    if WIN: inspect_profile(lib,meta,prof)
    log("Written: selected",meta.get("appliedId")==PROFILE,"names",[e["name"] for e in meta["entries"]],"url matches",prof.get("inferenceGatewayBaseUrl")==BASE,"discovery",prof.get("modelDiscoveryEnabled"),"alias length",len(prof.get("inferenceModels",[{}])[0].get("name","")))
    key = prof.get("inferenceGatewayApiKey", "")
    written = (ok and meta.get("appliedId") == PROFILE and [e.get("name") for e in meta.get("entries", [])] == ["Acme", "Unsloth"]
               and prof.get("inferenceGatewayBaseUrl") == BASE and re.fullmatch(r"claude-unsloth-[a-f0-9]{32}", prof.get("inferenceModels", [{}])[0].get("name",""))
               and prof.get("modelDiscoveryEnabled") is False and key.startswith("sk-unsloth-"))
    (OUT / "written-profile.json").write_text(json.dumps({**prof, "inferenceGatewayApiKey": key[:14] + "..."}, indent=2))
    (OUT / "written-meta.json").write_text(json.dumps(meta, indent=2))
    result("config written as designed", written, s.text()[-1500:])
    if not written:
        raise RuntimeError("Missing or invalid gateway profile")
    record = lib.parent / ".unsloth.json"
    result("Recovery file excludes the temporary API key", record.exists() and key not in record.read_text())
    duplicate = subprocess.run([UNSLOTH,"start","claude","--app"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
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
    s.wait(140)
    time.sleep(3)
    result("stop: switched back message", "Switched Claude Desktop back" in s.text(), s.text()[-600:])
    result("stop: Claude quit", not claude_pids())
    after = snapshot()
    result("stop: byte-exact restore", after == before, json.dumps({"before": before, "after": after}))
    result("stop: key revoked", key_status(key) == 401, key_status(key))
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
    result("recovery revoked the killed session's key", key_status(key2) == 401, key_status(key2))
    time.sleep(21)
    shot("relaunched-after-recovery")
    result("Model name rotated", prof3["inferenceModels"][0]["name"] != prof["inferenceModels"][0]["name"])
    s3.interrupt()
    s3.wait(240)
    time.sleep(3)
    result("final: byte-exact restore", snapshot() == before, json.dumps(snapshot()))
    result("final: key revoked", key_status(prof3["inferenceGatewayApiKey"]) == 401)
    result("final: Claude quit", not claude_pids())
    result("Recovery record removed", not record.exists())
    open_claude()
    time.sleep(21)
    result("Reopened with original library", bool(claude_pids()) and snapshot()==before)
    shot("claude-reopened-normal")
    quit_claude()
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
