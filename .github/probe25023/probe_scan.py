"""Is a folder that was added before the update still scanned? Lists every On Device row, unfiltered."""
import os
from scan_probe import Studio, emit, repo_dirs

base, head = repo_dirs()
W = os.path.expanduser("~/probe")
F = os.environ.get("OLD_FOLDER", "/mnt/c/Program Files/ProbeApp/models")


def listing(s, note):
    _, a = s.req("GET", "/api/hub/local")
    emit("ondevice-all", arm=s.arm, note=note, models=[(m.get("display_name"), m.get("path"), m.get("source"), m.get("load_id")) for m in a["models"]])
    _, b = s.req("GET", "/api/models/local")
    emit("ondevice-all-models-api", arm=s.arm, note=note, models=[(m.get("display_name"), m.get("path"), m.get("source")) for m in b.get("models", [])] if isinstance(b, dict) else b)


s = Studio("base", base, f"{W}/home-scan", 9433).start()
listing(s, "no custom folder")
s.add("hub", F, keep=True)
listing(s, "old folder added on the merge base")
s.stop()
u = Studio("head", head, s.home, 9433)
u.password = s.password
u.start()
u.rows(note="PR on the same home")
listing(u, "PR on the same home")
u.stop()
print("PROBE_DONE", flush=True)
