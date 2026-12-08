import os, random, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
tree = sys.argv[1]
sys.path.insert(0, str(Path(tree) / "studio" / "backend"))
from core.inference import tools
CMD = os.path.join(os.environ["SystemRoot"], "System32", "cmd.exe")
rng = random.Random(22221)
files = ["a.txt", "b.txt", '"a b.txt"', "*.txt", "*.one", "*.none", "x.one", "sub\\*", "nonexist.txt", "con", "CON", "con:", "con.txt", "nul", "a.txt,b.txt"]
progs = ["more", "MORE.COM", "more /E", "more +1", "more /S", "type", "copy", "copy /y", "findstr line", "findstr /c:line", "find \"line\"", "sort", "sort /o out.txt", "echo", "dir /b", "fc"]
seps = [" & ", " && ", " | ", " || "]
reds = ["", "", "", " < a.txt", " < con", " <con", " > out.txt", " 2>nul", " >nul", " < nul"]
pre = ["", "", "", "@", "if exist a.txt ", "cmd /c ", "call "]
def simple():
    p = rng.choice(progs)
    args = " ".join(rng.choice(files) for _ in range(rng.choice([0, 1, 1, 2, 2, 3])))
    return f"{rng.choice(pre)}{p} {args}{rng.choice(reds)}".strip()
cmds = set()
while len(cmds) < int(sys.argv[2]):
    c = simple()
    for _ in range(rng.choice([0, 0, 1])):
        c += rng.choice(seps) + simple()
    if rng.random() < 0.08:
        c = c.replace("&", "^&", 1)
    if rng.random() < 0.06:
        c = f'cmd /c "{c}"'
    cmds.add(c)
extra = [l for l in Path(sys.argv[3]).read_text().splitlines() if l.strip()] if len(sys.argv) > 3 else []
cmds = sorted(cmds) + extra
def run(c):
    d = tempfile.mkdtemp()
    for n in ("a", "b"):
        Path(d, f"{n}.txt").write_text("".join(f"{n} line {k}\n" for k in range(3)))
    Path(d, "x.one").write_text("one\n"); Path(d, "a b.txt").write_text("sp\n")
    os.makedirs(Path(d, "sub")); Path(d, "sub", "s1.txt").write_text("s\n"); Path(d, "sub", "s2.txt").write_text("s\n")
    refused = tools._cmd_waits_for_a_key(c, d)
    p = subprocess.Popen([CMD, "/c", c], cwd=d, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        p.communicate(timeout=6); hang = False
    except subprocess.TimeoutExpired:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True); p.communicate(); hang = True
    return c, hang, refused
with ThreadPoolExecutor(8) as ex:
    res = list(ex.map(run, cmds))
tally = {}
for c, h, r in res:
    k = ("hang" if h else "ok") + "/" + ("refused" if r else "allowed")
    tally[k] = tally.get(k, 0) + 1
    if h != r:
        print(f"MISMATCH hang={h} refused={r} {c!r}")
print("TALLY", len(res), tally)
