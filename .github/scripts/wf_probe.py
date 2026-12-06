import json
import os
import sys

ROOT = r"C:\wfprobe"
VARIANTS = {
    "plain": ROOT + r"\real\repo",
    "upper": r"C:\WFPROBE\REAL\REPO",
    "verbatim": "\\\\?\\" + ROOT + r"\real\repo",
    "junction": ROOT + r"\junc\repo",
    "symlinkd": ROOT + r"\symd\repo",
    "subst": "X:\\repo",
    "mapped": "Z:\\repo",
    "unc": r"\\localhost\wfshare\repo",
    "vhd_ntfs": "V:\\repo",
    "vhd_exfat": "W:\\repo",
    "vhd_fat32": "Y:\\repo",
    "vhd_refs": "R:\\repo",
}


def ident(fn, p):
    try:
        st = fn(p)
        return f"{st.st_dev}:{st.st_ino}"
    except OSError as e:
        return f"ERR {type(e).__name__} {e.winerror if hasattr(e, 'winerror') else ''}"


def raw(label):
    print(f"RAW {label} python={sys.version.split()[0]} winver={sys.getwindowsversion()[:3]}")
    for name, p in VARIANTS.items():
        try:
            real = os.path.realpath(p)
        except OSError as e:
            real = f"ERR {e}"
        print(f"RAW {label} {name:10} stat={ident(os.stat, p):42} lstat={ident(os.lstat, p):42} realpath={real}")


def backend(phase):
    os.environ["UNSLOTH_STUDIO_HOME"] = ROOT + r"\studiohome"
    os.environ["UNSLOTH_STUDIO_PROJECTS_HOME"] = ROOT + r"\projects"
    os.makedirs(ROOT + r"\projects", exist_ok = True)
    sys.path.insert(0, os.path.join(os.getcwd(), "studio", "backend"))
    from storage import studio_db
    from core.rag import folder_sync

    try:
        from routes.chat_history import _checked_project_folder
    except Exception as e:
        print(f"BACKEND note: routes import failed ({type(e).__name__}: {e}); using os.stat for identity")

        def _checked_project_folder(path):
            st = os.stat(path)
            return path, (st.st_dev, st.st_ino)

    for name, p in VARIANTS.items():
        pid = f"wf-{name}"
        if phase == "pick":
            try:
                norm = folder_sync.validate_folder_path(p)
                path, identity = _checked_project_folder(norm)
                studio_db.upsert_chat_project({"id": pid, "name": pid, "createdAt": 1, "updatedAt": 1})
                studio_db.set_chat_project_working_folder(pid, path, identity)
            except Exception as e:
                detail = getattr(e, "detail", None) or e
                print(f"BACKEND {phase:22} {name:10} PICK_REFUSED {type(e).__name__}: {detail}")
                continue
        proj = studio_db.get_chat_project(pid)
        if not proj or not proj.get("workingFolder"):
            print(f"BACKEND {phase:22} {name:10} (not picked)")
            continue
        path = proj["workingFolder"]
        print(
            f"BACKEND {phase:22} {name:10} status={studio_db.project_working_folder_status(proj)!s:9} "
            f"available={studio_db.available_project_working_folder(proj) is not None!s:5} "
            f"saved={proj.get('workingFolderIdentity')} now={ident(os.lstat, path)} stored_path={path} "
            f"realpath_now={os.path.realpath(path)}"
        )


if __name__ == "__main__":
    if sys.argv[1] == "raw":
        raw(sys.argv[2])
    else:
        backend(sys.argv[2])
