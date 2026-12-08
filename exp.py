import os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
tree = sys.argv[1]
sys.path.insert(0, str(Path(tree) / "studio" / "backend"))
from core.inference import tools, mxc_runtime
src = Path(os.environ["UNSLOTH_MXC_NATIVE_PACKAGE"]); dst = mxc_runtime._installed_package_root()
dst.parent.mkdir(parents=True, exist_ok=True); shutil.copytree(src, dst, dirs_exist_ok=True)
tools._windows_bash = lambda: None
CMD = os.path.join(os.environ["SystemRoot"], "System32", "cmd.exe")
def fixture(d):
    d = Path(d)
    for n in ("a", "b"): (d / f"{n}.txt").write_text("".join(f"{n} line {k}\n" for k in range(3)))
    (d / "empty.txt").write_text(""); (d / "empty2.txt").write_text("")
    (d / "one1.txt").write_text("o1\n"); (d / "one2.txt").write_text("o2\n"); (d / "x.one").write_text("x\n")
    (d / "big.txt").write_text("".join(f"big {k}\n" for k in range(300)))
    (d / "sub").mkdir(exist_ok=True); (d / "sub" / "s1.txt").write_text("s1\n"); (d / "sub" / "s2.txt").write_text("s2\n")
def summ(out):
    lines = [l for l in out.replace("\r", "").split("\n") if l.strip()]
    return f"n={len(lines)} " + " | ".join(lines[:2] + (["..."] + lines[-2:] if len(lines) > 4 else lines[2:]))[:150]
for i, c in enumerate(l for l in Path(sys.argv[2]).read_text().splitlines() if l.strip()):
    d = tempfile.mkdtemp(); fixture(d)
    p = subprocess.Popen([CMD, "/c", c], cwd=d, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        out = p.communicate(timeout=8)[0].decode("mbcs", "replace"); plain = "ok  "
    except subprocess.TimeoutExpired:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True); out = (p.communicate()[0] or b"").decode("mbcs", "replace"); plain = "HANG"
    session = f"__LOCALID_exp_{i}"; fixture(tools._get_workdir(session))
    r = tools._bash_exec(c, None, 8, session, tool_execution_mode="required")
    mxc = "HANG" if "timed out" in r else "ok  "
    print(f"plain={plain} mxc={mxc} {c!r:32} plain_out[{summ(out)}] mxc_out[{summ(r)}]", flush=True)
