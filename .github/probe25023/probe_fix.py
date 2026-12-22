"""State saved by the merge base (linked documents, a custom folder in Program Files, a linked second drive), opened by the PR and by the PR plus the fix."""
import json, os, sys, time
from scan_probe import Studio, emit
A = os.path.expanduser("~/arms"); W = os.path.expanduser("~/probe"); PF = "/mnt/c/Program Files/ProbeApp"
bad = []
def check(label, what, ok, want):
    emit("CHECK", arm=label, what=what, works=ok, expected=want)
    if ok != want: bad.append((label, what))
def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True); open(path, "w").write(text + "\n")
def sync(s, fid, note):
    st, r = s.req("POST", f"/api/rag/linked-folders/{fid}/sync", timeout=900)
    for _ in range(400):
        _, b = s.req("GET", f"/api/rag/linked-folder-jobs/{r['job']['id']}", timeout=900); j = b.get("job", b)
        if j.get("completedAt"): break
        time.sleep(1)
    _, fs = s.req("GET", "/api/rag/linked-folders", timeout=900); f = next(x for x in fs["linkedFolders"] if x["id"] == fid)
    _, d = s.req("GET", f"/api/rag/knowledge-bases/{f['scopeId']}/documents", timeout=900)
    docs = sorted(x["filename"] for x in d["documents"])
    emit("sync", arm=s.arm, folder=f["displayName"], note=note, status=j.get("status"), error=j.get("error"), folderStatus=f.get("status"), docs=docs)
    return j.get("status") == "completed", docs
for n, (label, works) in enumerate((("pr", False), ("fix", True))):
    D = f"{PF}/docs-{label}"; V = "/mnt/v"
    write(f"{D}/top.txt", "The top file talks about apples."); write(f"{D}/sub/sub.txt", "The sub file talks about oranges.")
    write(f"{V}/notes/a.txt", "Notes about bread."); write(f"{V}/Program Files/App/readme.txt", "A readme about butter.")
    env = {"UNSLOTH_RAG_SOURCE_FOLDERS": json.dumps([D, V])}
    s = Studio("base", f"{A}/base", f"{W}/home-{label}", 9450 + n, env).start(); ids = {}
    st, row = s.add("hub", f"{PF}/models", keep=True, tag="scan-folder")
    _, src = s.req("GET", "/api/rag/server-source-folders"); emit("sources", body=src)
    for f in src["folders"]:
        _, kb = s.req("POST", "/api/rag/knowledge-bases", {"name": f"kb {len(ids)}"})
        st, l = s.req("POST", f"/api/rag/knowledge-bases/{kb['id']}/server-linked-folders", {"serverFolderId": f["id"], "autoSync": False}, timeout=900)
        emit("link", status=st, body=l); ids[len(ids)] = l["linkedFolder"]["id"]
    for i in ids: assert sync(s, ids[i], "merge base")[0]
    s.stop()
    u = Studio(label, f"{A}/{label}", s.home, 9450 + n, {**env, "UNSLOTH_STUDIO_MODELS_DIRS": f"{PF}/models"}); u.password = s.password; u.start()
    log = open(u.logpath, errors="replace").read(); skipped = [x for x in log.splitlines() if "--models-dir folder skipped" in x]
    emit("models-dir", arm=label, log=skipped); check(label, "relaunch with --models-dir on the same folder", not skipped, works)
    write(f"{D}/new-top.txt", "Plums."); write(f"{D}/sub/new-sub.txt", "Cherries."); write(f"{V}/notes/new-{label}.txt", "Jam.")
    for i in ids:
        ok, docs = sync(u, ids[i], "after the update, new files added"); in_v = any("bread" in d or d == "a.txt" for d in docs)
        check(label, "sync of the linked drive" if in_v else "sync of the folder in Program Files", ok, works)
        if works: check(label, "new sub-folder file indexed", f"new-{label}.txt" in docs if in_v else {"new-sub.txt", "sub.txt", "top.txt"} <= set(docs), True)
        ok2, docs2 = sync(u, ids[i], "again"); check(label, "second sync", ok2 and docs2 == docs, works)
    st, b = u.add("hub", f"{PF}/models", recursive=True, keep=True, tag="switch"); check(label, "Sub-folders switch on the old folder", st == 201, works)
    for p in ("/mnt/c/Windows/System32", f"{PF}/other"):
        os.makedirs(f"{PF}/other", exist_ok=True)
        for api in ("hub", "models"): st, _ = u.add(api, p, tag="new-system-folder"); check(label, f"{api} add {p}", st == 201, False)
    assert os.path.isfile(f"{V}/Program Files/App/readme.txt")
    u.stop()
print("PROBE_BAD" if bad else "PROBE_ALL_AS_EXPECTED", bad, flush=True)
sys.exit(bool(bad))
