"""Linked document folder and Models folder under Program Files: merge base first, then the PR (or the patched PR) on the same home."""
import json
import os
import time
from scan_probe import Studio, emit, repo_dirs

base, head = repo_dirs()
W = os.path.expanduser("~/probe")
PF = "/mnt/c/Program Files/ProbeApp"
D = f"{PF}/docs-" + os.environ.get("PROBE_LABEL", "pr")
ENV = {"UNSLOTH_RAG_SOURCE_FOLDERS": json.dumps([D])}


def write(rel, text):
    os.makedirs(os.path.dirname(f"{D}/{rel}"), exist_ok=True)
    with open(f"{D}/{rel}", "w") as f:
        f.write(text + "\n")


def sync(s, fid, note):
    st, again = s.req("POST", f"/api/rag/linked-folders/{fid}/sync", timeout=900)
    job = again["job"]["id"]
    for _ in range(400):
        _, body = s.req("GET", f"/api/rag/linked-folder-jobs/{job}", timeout=900)
        j = body.get("job", body)
        if j.get("completedAt"):
            break
        time.sleep(1)
    _, folders = s.req("GET", "/api/rag/linked-folders", timeout=900)
    f = folders["linkedFolders"][0]
    _, d = s.req("GET", f"/api/rag/knowledge-bases/{f['scopeId']}/documents", timeout=900)
    emit("sync", arm=s.arm, note=note, job={k: j.get(k) for k in ("status", "indexedFiles", "removedFiles", "error")},
         folder={k: f.get(k) for k in ("status", "error", "documentCount")}, docs=sorted(x["filename"] for x in d["documents"]))


write("top.txt", "The top file talks about apples.")
write("sub/sub.txt", "The sub file talks about oranges.")
s = Studio("base", base, f"{W}/home-docs", 9433, ENV).start()
s.add("hub", f"{PF}/models", keep=True, tag="scan-folder")
emit("hf-home", arm="base", status=s.req("PUT", "/api/settings/hugging-face-cache", {"cache_home": f"{PF}/hf"})[0])
_, kb = s.req("POST", "/api/rag/knowledge-bases", {"name": "Demo docs"})
_, src = s.req("GET", "/api/rag/server-source-folders")
_, linked = s.req("POST", f"/api/rag/knowledge-bases/{kb['id']}/server-linked-folders",
                  {"serverFolderId": src["folders"][0]["id"], "autoSync": False}, timeout=900)
fid = linked["linkedFolder"]["id"]
sync(s, fid, "first index")
sync(s, fid, "nothing changed")
s.stop()

u = Studio("head", head, s.home, 9433, ENV)
u.password = s.password
u.start()
u.add("hub", f"{PF}/models", recursive=True, keep=True, tag="switch-subfolders-on")
u.add("hub", "/mnt/c/Windows/System32", tag="new-system-folder")
sync(u, fid, "nothing changed")
write("new-top.txt", "A new top file about plums.")
write("sub/new-sub.txt", "A new sub file about cherries.")
sync(u, fid, "one new file on top, one in sub")
repo = "hf-internal-testing/tiny-random-LlamaForCausalLM"
emit("download", arm="head", answer=u.req("POST", "/api/hub/download", {"repo_id": repo}))
for _ in range(60):
    st, body = u.req("GET", f"/api/hub/download-status?repo_id={repo.replace('/', '%2F')}")
    if isinstance(body, dict) and body.get("state") in ("complete", "completed", "error", "failed"):
        break
    time.sleep(2)
hub = f"{PF}/hf/hub"
emit("download-done", arm="head", body=body, hub=os.listdir(hub) if os.path.isdir(hub) else None)
u.stop()
print("PROBE_DONE", flush=True)
