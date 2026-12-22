import os
import time
from scan_probe import Studio, emit, matrix, repo_dirs

U = os.environ["USERPROFILE"]
W = os.path.join(U, "probe")
base, head = repo_dirs()
M = os.path.join(W, "Models")
PATHS = [
    r"C:\Windows", r"c:\windows\system32", "C:/Windows/System32", "\\\\?\\C:\\Windows", "\\\\.\\C:\\Windows",
    r"C:\Program Files", r"C:\PROGRAM FILES\ProbeModels", r"C:\Program Files (x86)", "\\\\?\\C:\\Program Files\\ProbeModels",
    "\\\\?\\UNC\\localhost\\C$\\Windows", "\\\\localhost\\C$\\Windows", "C:\\", r"C:\ProgramData",
    M, M.upper(), M.replace("\\", "/"), M + "\\", "\\\\?\\" + M, "~\\probe\\Models", "~/probe/Models",
    os.path.join(W, "winlink"), "C:", "Windows",
]
for arm, repo, port in (("base", base, 9431), ("head", head, 9432)):
    s = Studio(arm, repo, os.path.join(W, f"home-{arm}"), port).start()
    matrix(s, PATHS)
    for first, second, second_path in (("hub", "models", M.upper()), ("models", "hub", M.lower()),
                                       ("models", "models", "\\\\?\\" + M), ("hub", "hub", "\\\\?\\" + M)):
        s.add(first, M, keep=True, tag="dup")
        s.add(second, second_path, keep=True, tag="dup")
        for r in s.rows(note=f"same folder typed twice, {first} then {second} as {second_path}"):
            s.req("DELETE", f"/api/hub/scan-folders/{r['id']}")
    s.stop()

s = Studio("base", base, os.path.join(W, "home-upgrade"), 9433).start()
s.add("models", "\\\\?\\C:\\Program Files\\ProbeModels", keep=True, tag="upgrade-add")
s.add("hub", M, keep=True, tag="upgrade-add")
s.rows(note="merge base, before the update")
s.local("stories260k", "merge base, before the update")
s.stop()
u = Studio("head", head, s.home, 9433)
u.password = s.password
u.start()
rows = u.rows(note="PR on the same home")
u.local("stories260k", "PR on the same home")
for r in rows:
    status, body = u.req("DELETE", f"/api/hub/scan-folders/{r['id']}")
    emit("remove", arm="head", path=r["path"], status=status, body=body)
u.rows(note="after removing every row")
u.stop()

for arm, repo, port in (("base", base, 9434), ("head", head, 9435)):
    ph = os.path.join(W, f"projects-{arm}")
    os.makedirs(ph, exist_ok=True)
    s = Studio(arm, repo, os.path.join(W, f"home-proj-{arm}"), port, {"UNSLOTH_STUDIO_PROJECTS_HOME": ph}).start()
    now = int(time.time() * 1000)
    status, p = s.req("POST", "/api/chat/projects", {"id": "probe123", "name": "Demo", "createdAt": now, "updatedAt": now})
    emit("project-create", arm=arm, status=status, body=p)
    before = os.listdir(ph)
    status, body = s.req("DELETE", "/api/chat/projects/probe123?delete_files=true")
    emit("project-delete", arm=arm, status=status, body=body, before=before, after=os.listdir(ph))
    s.stop()
print("PROBE_DONE", flush=True)
