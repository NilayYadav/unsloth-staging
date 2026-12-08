import os, random, shutil, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
tree, profile, n_gen = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.path.insert(0, str(Path(tree) / "studio" / "backend"))
from core.inference import tools, mxc_runtime
src = Path(os.environ["UNSLOTH_MXC_NATIVE_PACKAGE"]); dst = mxc_runtime._installed_package_root()
dst.parent.mkdir(parents=True, exist_ok=True); shutil.copytree(src, dst, dirs_exist_ok=True)
tools._windows_bash = lambda: None
checker = tools._cmd_waits_for_a_key
if profile == "cmd_fallback":
    tools._windows_bash_userland_dirs = lambda: []
    tools._resolve_trusted_windows_git = lambda: ("", "")
kw = {"tool_execution_mode": "required"} if profile == "cmd_isolated" else {"disable_sandbox": True}
assert tools._terminal_profile(profile != "cmd_isolated") == profile
rng = random.Random(int(sys.argv[4]))
files = ["a.txt", "b.txt", '"a b.txt"', "*.txt", "*.one", "*.none", "x.one", "sub\\*", "nonexist.txt", "empty.txt", "sub",
         "con", "CON", "con:", "con.txt", "CONIN$", "nul", "a.txt,b.txt", "one1.txt", "%X%"]
progs = ["more", "MORE.COM", "more /E", "more/E", "more +1", "more +3", "more /S", "type", "copy", "copy /y", "copy /b",
         "findstr line", "findstr /c:line", "find \"line\"", "sort", "sort /o out.txt", "echo", "dir /b", "set /p v=", "fc"]
seps = [" & ", " && ", " | ", " || "]
reds = ["", "", "", "", " < a.txt", " < con", " <con", " < CONIN$", " > out.txt", " 2>nul", " >nul", " < nul"]
pre = ["", "", "", "@", "if exist a.txt ", "cmd /c ", "call ", "cd sub & ", "for %f in (a.txt) do @"]
def simple():
    p = rng.choice(progs)
    args = " ".join(rng.choice(files) for _ in range(rng.choice([0, 1, 1, 2, 2, 3])))
    return f"{rng.choice(pre)}{p} {args}{rng.choice(reds)}".strip()
cmds = set()
while len(cmds) < n_gen:
    c = simple()
    for _ in range(rng.choice([0, 0, 1])):
        c += rng.choice(seps) + simple()
    if rng.random() < 0.08:
        c = c.replace("&", "^&", 1)
    if rng.random() < 0.06:
        c = f'cmd /c "{c}"'
    cmds.add(c)
for extra in sys.argv[5:]:
    cmds.update(l for l in Path(extra).read_text().splitlines() if l.strip())
cmds = sorted(cmds)
def fixture(d):
    d = Path(d)
    for n in ("a.txt", "b.txt", "a b.txt", "x.one"):
        (d / n).write_text("".join(f"{n} line {k}\n" for k in range(3)))
    (d / "empty.txt").write_text(""); (d / "one1.txt").write_text("o1\n")
    (d / "sub").mkdir(exist_ok=True)
    for n in ("s1.txt", "s2.txt"): (d / "sub" / n).write_text("s line 0\ns line 1\n")
decided = {}
for i, c in enumerate(cmds):
    session = f"__LOCALID_fz_{profile}_{i}"
    wd = tools._get_workdir(session); fixture(wd)
    decided[i] = checker(c, wd, profile == "cmd_isolated")
tools._cmd_waits_for_a_key = lambda *a, **k: False  # from here on, run exactly what main runs
def run(ic):
    i, c = ic
    session = f"__LOCALID_fz_{profile}_{i}"
    refused = decided[i]
    t = time.time()
    try:
        r = tools._bash_exec(c, None, 6, session, **kw)
    except Exception as e:
        r = f"EXC {e}"
    hang = "timed out after" in r
    return c, hang, refused, round(time.time() - t, 1)
with ThreadPoolExecutor(4) as ex:
    res = list(ex.map(run, enumerate(cmds)))
tally = {}
for c, h, r, dt in res:
    k = ("hang" if h else "ok") + "/" + ("refused" if r else "allowed")
    tally[k] = tally.get(k, 0) + 1
    if h != r:
        cond = "COND" if ("&&" in c or "||" in c) else "PLAIN"
        print(f"MISMATCH {profile} {cond} hang={h} refused={r} {dt}s {c!r}", flush=True)
print(f"TALLY {profile} {len(res)} {tally}", flush=True)
