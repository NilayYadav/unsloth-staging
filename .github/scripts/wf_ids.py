import ctypes
import os
import sys
from ctypes import wintypes

k32 = ctypes.WinDLL("kernel32", use_last_error = True)
k32.CreateFileW.restype = wintypes.HANDLE
k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]


class BHFI(ctypes.Structure):
    _fields_ = [("attr", wintypes.DWORD), ("ct", wintypes.FILETIME), ("at", wintypes.FILETIME), ("wt", wintypes.FILETIME),
                ("serial", wintypes.DWORD), ("sh", wintypes.DWORD), ("sl", wintypes.DWORD), ("links", wintypes.DWORD),
                ("ih", wintypes.DWORD), ("il", wintypes.DWORD)]


class FILE_ID_INFO(ctypes.Structure):
    _fields_ = [("serial", ctypes.c_ulonglong), ("fid", ctypes.c_ubyte * 16)]


def handle_ids(path):
    h = k32.CreateFileW(path, 0, 7, None, 3, 0x02000000, None)
    if h == wintypes.HANDLE(-1).value:
        return "open failed"
    try:
        a = BHFI()
        k32.GetFileInformationByHandle(wintypes.HANDLE(h), ctypes.byref(a))
        b = FILE_ID_INFO()
        ok = k32.GetFileInformationByHandleEx(wintypes.HANDLE(h), 18, ctypes.byref(b), ctypes.sizeof(b))
        fid128 = int.from_bytes(bytes(b.fid), "little") if ok else None
        return f"serial32={a.serial} index64={(a.ih << 32) | a.il} serial64={b.serial if ok else None} fileid128={fid128}"
    finally:
        k32.CloseHandle(wintypes.HANDLE(h))


label = sys.argv[1]
print(f"IDS {label} python={sys.version.split()[0]} build={sys.getwindowsversion()[:3]}")
for p in sys.argv[2:]:
    if not os.path.isdir(p):
        continue
    f = os.path.join(p, "probe.txt")
    open(f, "a").close()
    st, ls = os.stat(p), os.lstat(p)
    with open(f) as fh:
        fst = os.fstat(fh.fileno())
    fs = os.stat(f)
    ent = [e for e in os.scandir(os.path.dirname(p)) if e.name.lower() == os.path.basename(p).lower()]
    es = ent[0].stat() if ent else None
    print(f"IDS {label} {p} dir.stat={st.st_dev}:{st.st_ino} dir.lstat={ls.st_dev}:{ls.st_ino} "
          f"scandir={(str(es.st_dev) + ':' + str(es.st_ino)) if es else None} file.stat_dev={fs.st_dev} file.fstat_dev={fst.st_dev} "
          f"file.stat_ino==fstat_ino={fs.st_ino == fst.st_ino} | handle: {handle_ids(p)}")
