import json
import os
import time
from scan_probe import Studio, emit, matrix, repo_dirs

base, head = repo_dirs()
W = os.path.expanduser("~/probe")
PF = "/mnt/c/Program Files/ProbeApp"
WU = os.environ["WIN_USER_DIR"]
PATHS = [
    "/mnt/c/Windows", "/mnt/c/Windows/System32", "/mnt/c/windows/system32", "/mnt/c/WINDOWS", "/mnt/c/Program Files",
    "/mnt/c/Program Files (x86)", f"{PF}/models", "/mnt/c/PROGRAM FILES/ProbeApp/models",
    f"{WU}/models", "/mnt/c/models", "/mnt/c/MODELS", "/mnt/c/models/", "/mnt/c/ProgramData", "/mnt/c", "/mnt",
    r"C:\Windows\System32", "C:/Windows", r"C:\Program Files\ProbeApp\models", r"C:\models", "c:/models",
    f"{W}/winlink", f"{W}/models", "~/probe/models", "/etc", "/run", "/",
]


def poll(s, job):
    for _ in range(180):
        status, body = s.req("GET", f"/api/rag/linked-folder-jobs/{job}")
        j = body.get("job", body) if isinstance(body, dict) else {}
        if j.get("status") in ("completed", "failed", "cancelled", "completed_with_errors") or j.get("completedAt"):
            return j
        time.sleep(1)
    return {"status": "timeout"}


def docs(s, kb):
    _, body = s.req("GET", f"/api/rag/knowledge-bases/{kb}/documents")
    return sorted(d.get("filename", "?") for d in body.get("documents", [])) if isinstance(body, dict) else body


for arm, repo, port in (("base", base, 9431), ("head", head, 9432)):
    s = Studio(arm, repo, f"{W}/home-{arm}", port).start()
    matrix(s, PATHS)
    for q in ("/mnt/c/Windows", "/mnt/c/Program Files", "/mnt/c/models"):
        status, body = s.req("GET", "/api/models/browse-folders?path=" + q.replace(" ", "%20"))
        emit("browse", arm=arm, path=q, status=status,
             body=body if status != 200 else {"current": body.get("current"), "entries": len(body.get("entries", []))})
    for tag, method, path, body in (
        ("set-hf-home", "PUT", "/api/settings/hugging-face-cache", {"cache_home": f"{PF}/hf-{arm}"}),
        ("move-library", "POST", "/api/library/locations/move", {"key": "images", "path": f"{PF}/img-{arm}"}),
    ):
        status, answer = s.req(method, path, body)
        emit(tag, arm=arm, status=status, body=answer)
    s.stop()

# Existing user: everything points into Program Files under the merge base, then the PR opens the same home.
ENV = {"UNSLOTH_RAG_SOURCE_FOLDERS": json.dumps([f"{PF}/docs"])}
s = Studio("base", base, f"{W}/home-upgrade", 9433, ENV).start()
s.add("hub", f"{PF}/models", keep=True, tag="upgrade-add")
s.add("models", "/mnt/c/comfy", keep=True, tag="upgrade-add")
emit("hf-home", arm="base", answer=s.req("PUT", "/api/settings/hugging-face-cache", {"cache_home": f"{PF}/hf"}))
emit("library-move", arm="base", answer=s.req("POST", "/api/library/locations/move", {"key": "uploads", "path": f"{PF}/library"}))
b = "probeboundary"
form = (f"--{b}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"note.txt\"\r\n"
        f"Content-Type: text/plain\r\n\r\nhello from the merge base\r\n--{b}--\r\n").encode()
emit("library-upload", arm="base", answer=s.req("POST", "/api/library/uploads", raw=form, ctype=f"multipart/form-data; boundary={b}"))
_, kb = s.req("POST", "/api/rag/knowledge-bases", {"name": "Demo docs"})
emit("kb", arm="base", body=kb)
kid = kb.get("id") or kb.get("knowledgeBase", {}).get("id")
_, src = s.req("GET", "/api/rag/server-source-folders")
emit("source-folders", arm="base", body=src)
status, linked = s.req("POST", f"/api/rag/knowledge-bases/{kid}/server-linked-folders", {"serverFolderId": src["folders"][0]["id"], "autoSync": False})
emit("link-docs", arm="base", status=status, body=linked)
fid = linked["linkedFolder"]["id"]
emit("sync-job", arm="base", job=poll(s, linked["job"]["id"]))
emit("kb-docs", arm="base", docs=docs(s, kid))
_, again = s.req("POST", f"/api/rag/linked-folders/{fid}/sync")
emit("sync-job", arm="base", note="second sync, nothing changed on disk", job=poll(s, again["job"]["id"]))
emit("kb-docs", arm="base", note="after second sync", docs=docs(s, kid))
s.add("hub", f"{PF}/models", recursive=True, keep=True, tag="toggle-subfolders")
s.rows(note="merge base, before the update")
s.local("probe", "merge base")
s.local("comfy", "merge base")
s.stop()

u = Studio("head", head, s.home, 9433, ENV)
u.password = s.password
u.start()
u.rows(note="PR on the same home")
u.rows("models", note="PR on the same home")
u.local("probe", "PR on the same home")
u.local("comfy", "PR on the same home")
u.add("hub", f"{PF}/models", recursive=False, keep=True, tag="toggle-subfolders")
u.rows(note="after switching Include subfolders off")
emit("hf-home", arm="head", answer=u.req("GET", "/api/settings/hugging-face-cache"))
emit("models-folder", arm="head", answer=u.req("GET", "/api/hub/models-folder"))
emit("hf-home-resave", arm="head", answer=u.req("PUT", "/api/settings/hugging-face-cache", {"cache_home": f"{PF}/hf"}))
emit("library-locations", arm="head", answer=u.req("GET", "/api/library/locations"))
status, lib = u.req("GET", "/api/library")
emit("library-items", arm="head", status=status, items=[i.get("name") for i in lib.get("items", [])])
emit("library-upload", arm="head", answer=u.req("POST", "/api/library/uploads", raw=form.replace(b"note.txt", b"note2.txt"), ctype=f"multipart/form-data; boundary={b}"))
emit("source-folders", arm="head", body=u.req("GET", "/api/rag/server-source-folders"))
emit("linked-folders", arm="head", body=u.req("GET", "/api/rag/linked-folders"))
emit("kb-docs", arm="head", note="before any sync", docs=docs(u, kid))
_, again = u.req("POST", f"/api/rag/linked-folders/{fid}/sync")
emit("sync-job", arm="head", note="nothing changed on disk", job=poll(u, again["job"]["id"]))
emit("kb-docs", arm="head", note="after one sync", docs=docs(u, kid))
emit("linked-folders", arm="head", note="after one sync", body=u.req("GET", "/api/rag/linked-folders"))
emit("library-reset", arm="head", answer=u.req("POST", "/api/library/locations/move", {"key": "uploads", "path": None}))
for r in u.rows(note="before removing"):
    status, body = u.req("DELETE", f"/api/hub/scan-folders/{r['id']}")
    emit("remove", arm="head", path=r["path"], status=status, body=body)
u.rows(note="after removing every row")
u.add("hub", f"{PF}/models", tag="upgrade-readd")
u.stop()
print("PROBE_DONE", flush=True)
