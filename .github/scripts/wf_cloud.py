import ctypes
import os
import sys
import uuid
from ctypes import wintypes

ROOT = r"C:\cloudroot"
REPO = ROOT + r"\Documents\proj\repo"
os.environ["UNSLOTH_STUDIO_HOME"] = r"C:\wfcloud\studiohome"
os.environ["UNSLOTH_STUDIO_PROJECTS_HOME"] = r"C:\wfcloud\projects"
os.makedirs(r"C:\wfcloud\projects", exist_ok = True)
os.makedirs(REPO, exist_ok = True)
open(REPO + r"\main.py", "w").write("print('hi')\n")
sys.path.insert(0, os.path.join(os.getcwd(), "studio", "backend"))
from storage import studio_db
from core.rag import folder_sync
from core.inference import tools

cf = ctypes.WinDLL("cldapi")
k32 = ctypes.WinDLL("kernel32", use_last_error = True)
k32.CreateFileW.restype = wintypes.HANDLE
k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]


class GUID(ctypes.Structure):
    _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]


class REG(ctypes.Structure):
    _fields_ = [("StructSize", wintypes.ULONG), ("ProviderName", wintypes.LPCWSTR), ("ProviderVersion", wintypes.LPCWSTR),
                ("SyncRootIdentity", ctypes.c_void_p), ("SyncRootIdentityLength", wintypes.DWORD),
                ("FileIdentity", ctypes.c_void_p), ("FileIdentityLength", wintypes.DWORD), ("ProviderId", GUID)]


class POL(ctypes.Structure):
    _fields_ = [("StructSize", wintypes.ULONG), ("HydP", wintypes.USHORT), ("HydM", wintypes.USHORT),
                ("PopP", wintypes.USHORT), ("PopM", wintypes.USHORT), ("InSync", wintypes.ULONG),
                ("HardLink", wintypes.ULONG), ("PlaceholderManagement", wintypes.ULONG)]


def hr(x):
    return f"0x{x & 0xFFFFFFFF:08X}"


def register():
    g = uuid.uuid4().bytes_le
    reg = REG(ctypes.sizeof(REG), "WfProbe", "1.0", None, 0, None, 0, GUID.from_buffer_copy(g))
    pol = POL(ctypes.sizeof(POL), 2, 0, 3, 0, 0, 0, 0)
    return hr(cf.CfRegisterSyncRoot(ROOT, ctypes.byref(reg), ctypes.byref(pol), 0))


def convert(path):
    h = k32.CreateFileW(path, 0xC0000000, 7, None, 3, 0x02200000, None)
    if h == wintypes.HANDLE(-1).value:
        return f"open failed {ctypes.get_last_error()}"
    try:
        ident = b"x"
        return hr(cf.CfConvertToPlaceholder(wintypes.HANDLE(h), ident, len(ident), 1, None, None))
    finally:
        k32.CloseHandle(wintypes.HANDLE(h))


def show(step):
    try:
        ls = os.lstat(REPO)
        ids = f"{ls.st_dev}:{ls.st_ino} attrs=0x{ls.st_file_attributes:X} reparse_tag=0x{getattr(ls, 'st_reparse_tag', 0):X}"
    except OSError as e:
        ids = f"LSTAT_ERROR winerror={e.winerror} {e.strerror}"
    proj = studio_db.get_chat_project("p1")
    status = studio_db.project_working_folder_status(proj) if proj else None
    try:
        out = tools.execute_tool("python", {"code": f"open('made_{step}.txt','w').write('x')"}, session_id = "project-p1") if proj else ""
    except Exception as e:
        out = f"EXC {type(e).__name__}: {e}"
    landed = os.path.exists(os.path.join(REPO, f"made_{step}.txt"))
    print(f"CLOUD {step:28} status={status!s:9} tool_wrote_in_folder={landed!s:5} ids={ids} tool_out={' '.join(str(out).split())[:160]}")


def pick(step):
    try:
        path = folder_sync.validate_folder_path(REPO)
        st = os.stat(path)
        studio_db.upsert_chat_project({"id": "p1", "name": "Repo", "createdAt": 1, "updatedAt": 1})
        studio_db.set_chat_project_working_folder("p1", path, (st.st_dev, st.st_ino))
        print(f"CLOUD {step:28} picked stored_path={path}")
    except Exception as e:
        print(f"CLOUD {step:28} PICK_REFUSED {type(e).__name__}: {getattr(e, 'detail', e)}")


pick("1-pick-plain-folder")
show("1_plain")
print("CLOUD register sync root:", register())
for p in (ROOT + r"\Documents", ROOT + r"\Documents\proj", REPO, REPO + r"\main.py"):
    print("CLOUD convert to placeholder", p, convert(p))
show("2_now_cloud_placeholder")
pick("3-repick-inside-cloud")
show("3_picked_as_cloud_folder")
print("CLOUD unregister sync root:", hr(cf.CfUnregisterSyncRoot(ROOT)))
show("4_cloud_unlinked")
print("CLOUD register again:", register())
for p in (ROOT + r"\Documents", ROOT + r"\Documents\proj", REPO):
    print("CLOUD convert again", p, convert(p))
show("5_cloud_relinked")
