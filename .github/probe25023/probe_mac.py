import os
from scan_probe import Studio, emit, matrix, repo_dirs

HOME = os.path.expanduser("~")
W = os.path.join(HOME, "probe")
base, head = repo_dirs()
CS = "/Volumes/CaseVol"

PATHS = [
    "/Library", "/library", "/LIBRARY", "/System", "/system", "/SYSTEM/Library", "/Library/Fonts",
    "/LIBRARY/Fonts", "/library/fonts", "/etc", "/ETC", "/private/ETC", "/Private/Var/tmp", "/TMP", "/VAR/tmp",
    f"{W}/libdoor", f"{W}/libdoorlower", f"{W}/Models", f"{W}/MODELS", f"{W}/Models/", "~/probe/Models",
    f"{HOME}/Library/Application Support", "/Applications", f"{CS}/library", f"{CS}/Library", f"{CS}/Models",
]

for arm, repo, port in (("base", base, 9431), ("head", head, 9432)):
    s = Studio(arm, repo, f"{W}/home-{arm}", port).start()
    matrix(s, PATHS)
    for first, second in (("hub", "models"), ("models", "hub"), ("models", "models"), ("hub", "hub")):
        note = f"{first} then {second}"
        s.add(first, f"{W}/Models", keep=True, tag="dup")
        s.add(second, f"{W}/MODELS", keep=True, tag="dup")
        for r in s.rows(note=f"same folder typed twice, {note}"):
            s.req("DELETE", f"/api/hub/scan-folders/{r['id']}")
    s.add("models", f"{CS}/Models", keep=True, tag="dup-case-sensitive-volume")
    s.add("models", f"{CS}/models", keep=True, tag="dup-case-sensitive-volume")
    for r in s.rows(note="two different folders on a case-sensitive volume"):
        s.req("DELETE", f"/api/hub/scan-folders/{r['id']}")
    s.add("models", f"{W}/Models", keep=True, tag="recursive")
    s.add("models", f"{W}/MODELS", recursive=True, keep=True, tag="recursive")
    s.rows(note="recursive turned on with another letter case")
    s.stop()

# Existing user: rows made by the merge base, then the PR on the same home.
s = Studio("base", base, f"{W}/home-upgrade", 9433).start()
s.add("models", "/library/probe-models", keep=True, tag="upgrade-add")
s.add("models", f"{W}/Models", keep=True, tag="upgrade-add")
s.add("models", f"{W}/MODELS", keep=True, tag="upgrade-add")
s.rows(note="merge base, before the update")
s.local("stories260k", "merge base, before the update")
s.stop()
u = Studio("head", head, s.home, 9433)
u.password = s.password
u.start()
rows = u.rows(note="PR on the same home")
u.rows("models", note="PR on the same home")
u.local("stories260k", "PR on the same home")
u.add("hub", "/library/probe-models", recursive=True, keep=True, tag="toggle-subfolders")
for r in rows:
    status, body = u.req("DELETE", f"/api/hub/scan-folders/{r['id']}")
    emit("remove", arm="head", path=r["path"], status=status, body=body)
u.rows(note="after removing every row")
u.add("models", "/library/probe-models", tag="upgrade-readd")
u.stop()

# Project deletion through the API.
for arm, repo, port in (("base", base, 9434), ("head", head, 9435)):
    s = Studio(arm, repo, f"{W}/home-proj-{arm}", port, {"UNSLOTH_STUDIO_PROJECTS_HOME": f"{W}/projects-{arm}"})
    os.makedirs(f"{W}/projects-{arm}", exist_ok=True)
    s.start()
    import time
    pid = "probe123"
    now = int(time.time() * 1000)
    status, p = s.req("POST", "/api/chat/projects", {"id": pid, "name": "Demo", "createdAt": now, "updatedAt": now})
    emit("project-create", arm=arm, status=status, body=p)
    before = os.listdir(f"{W}/projects-{arm}")
    status, body = s.req("DELETE", f"/api/chat/projects/{pid}?delete_files=true")
    emit("project-delete", arm=arm, status=status, body=body, before=before, after=os.listdir(f"{W}/projects-{arm}"))
    s.stop()
print("PROBE_DONE", flush=True)
