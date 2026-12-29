"""Real Studio server on this OS: create projects from the paths a system folder dialog returns."""
import json, os, platform, sys, urllib.error, urllib.request, uuid
from pathlib import Path

BASE, AUTH_DIR, PW = sys.argv[1], Path(sys.argv[2]), "Folder-probe-pw-1!"
EXPECT_FIX = os.environ.get("EXPECT_FIX", "1") == "1"
token, failed = None, []


def call(method, path, body=None):
    headers = {"content-type": "application/json"}
    if token:
        headers["authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, method=method, headers=headers, data=data)
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            return res.status, json.loads(res.read() or b"null")
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"null")


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'} {name} | {detail}", flush=True)
    if not ok:
        failed.append(name)


def create(path):
    pid = str(uuid.uuid4())
    status, body = call("POST", "/api/chat/projects", {"id": pid, "name": "probe", "createdAt": 1, "updatedAt": 1, "serverPath": str(path)})
    found, saved = call("GET", f"/api/chat/projects/{pid}?require_workspace=false")
    return status, body, saved if found == 200 else None


def saves(name, path):
    status, body, saved = create(path)
    folder = (saved or {}).get("workingFolder") or ""
    ok = status == 200 and folder and os.path.samefile(folder, path) and Path(folder).name == Path(os.path.realpath(path)).name
    check(name, ok and not folder.startswith("\\\\?\\"), f"{status} {path!r} -> {folder!r} status={(saved or {}).get('workingFolderStatus')} {body.get('detail', '') if status != 200 else ''}")


def refuses(name, path, want=""):
    status, body, saved = create(path)
    detail = str((body or {}).get("detail"))
    check(name, 400 <= status < 500 and saved is None and want in detail, f"{status} {path!r} left_project={saved is not None} {detail}")


print(platform.platform(), "| home", Path.home())
_, health = call("GET", "/api/health")
check("server takes plain paths and cannot check signed ones", health.get("project_folder_paths_supported") is True and health.get("native_path_leases_supported") is False, str({k: v for k, v in health.items() if "path" in k}))
boot = AUTH_DIR / ".bootstrap_password"
for pw in [p for p in (boot.read_text().strip() if boot.exists() else "", PW) if p]:
    status, body = call("POST", "/api/auth/login", {"username": "unsloth", "password": pw})
    if status == 200:
        token = body["access_token"]
        if body.get("must_change_password"):
            status, body = call("POST", "/api/auth/change-password", {"current_password": pw, "new_password": PW})
            token = body["access_token"]
        break
check("owner login", token is not None)

root = Path.home() / "folder-probe"
names = ["plain", "with space", "Größe 日本", "MixedCase", "a.b-c_d"]
if os.name != "nt":
    names.append("trailing ")
    (root / "trailing").mkdir(parents=True, exist_ok=True)
for name in names:
    (root / name).mkdir(parents=True, exist_ok=True)
    (root / name / "file.txt").write_text("x")
    saves(f"folder {name!r}", root / name)
saves("path with trailing separator", str(root / "plain") + os.sep)
for known in ("Documents", "Desktop"):
    folder = Path.home() / known / "probe-project"
    folder.mkdir(parents=True, exist_ok=True)
    saves(f"inside {known}", folder)
long = root / ("long-" + "x" * 90) / ("y" * 90)
if os.name != "nt":
    long.mkdir(parents=True, exist_ok=True)
    saves("long path", long)
else:
    p = str(root / "plain")
    saves("lower-case drive letter", p[0].lower() + p[1:])
    saves("forward slashes", p.replace("\\", "/"))
    refuses("unmapped UNC share", r"\\localhost\nosuchshare\x")

outside = Path("D:/probe-outside") if os.name == "nt" and Path("D:/").exists() else Path("/private/tmp/probe-outside" if sys.platform == "darwin" else "/opt/probe-outside")
try:
    outside.mkdir(parents=True, exist_ok=True)
except PermissionError:
    outside = Path("/opt")
refuses("folder outside home", outside, "as a working folder" if EXPECT_FIX else "places Unsloth can browse")
refuses("missing folder", root / "nope")
refuses("a file", root / "plain" / "file.txt")

status, body = call("GET", "/api/chat/project-folder-access")
check("folder access is open on loopback", body.get("serverPath") is True, str(body))
status, lan = call("POST", "/api/settings/lan-access/start")
print("lan start", status, str(lan)[:200])
_, body = call("GET", "/api/chat/project-folder-access")
check("folder access closes with LAN access on", body.get("serverPath") is False, str(body))
refuses("create with LAN access on", root / "plain", "Turn off LAN")
status, lan = call("POST", "/api/settings/lan-access/stop")
print("lan stop", status, str(lan)[:200])
_, body = call("GET", "/api/chat/project-folder-access")
check("folder access opens again with LAN access off", body.get("serverPath") is True, str(body))
print("RESULT", "FAILED " + ", ".join(failed) if failed else "ALL PASSED")
sys.exit(bool(failed))
