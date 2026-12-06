import os
import sys

phase, label, home, repo = sys.argv[1:5]
os.environ["UNSLOTH_STUDIO_HOME"] = home + r"\studiohome"
os.environ["UNSLOTH_STUDIO_PROJECTS_HOME"] = home + r"\projects"
os.makedirs(home + r"\projects", exist_ok = True)
sys.path.insert(0, os.getcwd())
from storage import studio_db
from core.inference import tools

pid = "p1"
if phase == "pick":
    os.makedirs(repo, exist_ok = True)
    with open(os.path.join(repo, "main.py"), "w") as f:
        f.write("print('hi')\n")
    from core.rag import folder_sync

    path = folder_sync.validate_folder_path(repo)
    st = os.stat(path)
    studio_db.upsert_chat_project({"id": pid, "name": "Repo", "createdAt": 1, "updatedAt": 1})
    studio_db.set_chat_project_working_folder(pid, path, (st.st_dev, st.st_ino))
proj = studio_db.get_chat_project(pid)
status = getattr(studio_db, "project_working_folder_status", lambda p: "n/a")(proj)
print(
    f"UPG {label} folder={proj.get('workingFolder')} saved={proj.get('workingFolderIdentity')} status={status} "
    f"available={studio_db.available_project_working_folder(proj)} workdir={tools._get_workdir('project-' + pid)}"
)
import re

safe = re.sub(r"[^A-Za-z0-9]+", "_", label)
py = f"py_{safe}.txt"
term = f"term_{safe}.txt"
for name, args in (
    ("python", {"code": f"import os\nopen({py!r}, 'w').write('x')\nprint('cwd', os.getcwd())"}),
    ("terminal", {"command": f"echo x > {term} && cd"}),
):
    try:
        out = tools.execute_tool(name, args, session_id = "project-" + pid)
    except Exception as e:
        out = f"EXC {type(e).__name__}: {e}"
    print(f"UPG {label} tool={name} output={' | '.join(str(out).split())[:420]}")
managed = os.path.join(proj.get("sandboxPath") or "", "")
for fname in (py, term):
    where = "CHOSEN_FOLDER" if os.path.exists(os.path.join(repo, fname)) else (
        "MANAGED_FOLDER" if managed and os.path.exists(os.path.join(managed, fname)) else "NOWHERE"
    )
    print(f"UPG {label} file={fname} landed={where}")
