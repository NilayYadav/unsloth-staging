import os
import re
import sys

ref, home = sys.argv[1], sys.argv[2]
tag = re.sub(r"[^A-Za-z0-9]+", "_", ref)
os.environ["UNSLOTH_STUDIO_HOME"] = os.path.join(home, "studiohome")
os.environ["UNSLOTH_STUDIO_PROJECTS_HOME"] = os.path.join(home, "projects")
os.makedirs(os.path.join(home, "projects"), exist_ok = True)
sys.path.insert(0, os.getcwd())
from storage import studio_db
from core.inference import tools

docs = os.path.join(os.path.expanduser("~"), "Documents")
targets = {"clean": os.path.join(docs, "wfext_clean"), "gitrepo": os.path.join(docs, "wfext_repo")}
for d in targets.values():
    os.makedirs(d, exist_ok = True)
    with open(os.path.join(d, "data.txt"), "w") as f:
        f.write("old\n")
os.makedirs(os.path.join(targets["gitrepo"], ".git"), exist_ok = True)
with open(os.path.join(targets["gitrepo"], "run.py"), "w") as f:
    f.write("print('x')\n")

studio_db.upsert_chat_project({"id": "p1", "name": "Repo", "createdAt": 1, "updatedAt": 1})
print(f"HOST {ref} managed_workdir={tools._get_workdir('project-p1')}")


def run(case, name, args, approved, check):
    try:
        out = tools.execute_tool(name, args, session_id = "project-p1", host_access_approved = approved)
    except Exception as e:
        out = f"EXC {type(e).__name__}: {e}"
    print(f"HOST {ref} {case:34} approved={approved!s:5} worked={check()!s:5} out={' '.join(str(out).split())[:230]}")


for kind, d in targets.items():
    for approved in (True, False):
        a = "ok" if approved else "no"
        lit = os.path.join(d, f"lit_{tag}_{a}.txt")
        run(f"{kind}: python new file, literal path", "python", {"code": f"open({lit!r}, 'w').write('x')"}, approved, lambda p = lit: os.path.exists(p))
        dyn = f"dyn_{tag}_{a}.txt"
        code = f"import os\np = os.path.join(os.path.expanduser('~'), 'Documents', {os.path.basename(d)!r}, {dyn!r})\nopen(p, 'w').write('x')"
        run(f"{kind}: python new file, built path", "python", {"code": code}, approved, lambda p = os.path.join(d, dyn): os.path.exists(p))
        data = os.path.join(d, "data.txt")
        marker = f"edit_{tag}_{a}"
        code = f"p = {data!r}\ns = open(p).read()\nopen(p, 'w').write(s + {marker!r} + '\\n')"
        run(f"{kind}: python edit existing file", "python", {"code": code}, approved, lambda p = data, m = marker: m in open(p).read())
        tf = os.path.join(d, f"term_{tag}_{a}.txt")
        run(f"{kind}: terminal new file", "terminal", {"command": f'echo x > "{tf}"'}, approved, lambda p = tf: os.path.exists(p))
