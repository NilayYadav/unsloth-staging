import os, sys, time
from pathlib import Path
sys.path.insert(0, os.getcwd())
from core.inference import tools
import shutil
from core.inference import mxc_runtime
src = Path(os.environ["UNSLOTH_MXC_NATIVE_PACKAGE"]); dst = mxc_runtime._installed_package_root()
dst.parent.mkdir(parents=True, exist_ok=True); shutil.copytree(src, dst, dirs_exist_ok=True)
leg = sys.argv[1]
def run(profile, command, **kw):
    session = f"__LOCALID_more_{profile}"
    wd = Path(tools._get_workdir(session))
    for n in ("a", "b"):
        (wd / f"{n}.txt").write_text("".join(f"{n} line {i}\n" for i in range(3)))
    t = time.time()
    r = tools._bash_exec(command, None, 20, session, **kw)
    print(f"[{leg}] [{profile}] {command!r} -> {time.time()-t:.1f}s :: {r.strip()[:160]!r}", flush=True)
orig = tools._windows_bash
tools._windows_bash = lambda: None
print(f"[{leg}] profile(required)={tools._terminal_profile()}")
for c in ("more a.txt b.txt", "more a.txt", "type a.txt b.txt", "dir /b & more a.txt b.txt"):
    run("cmd_isolated", c, tool_execution_mode="required")
print(f"[{leg}] profile(host)={tools._terminal_profile(True)}")
for c in ("more a.txt b.txt", "type a.txt b.txt"):
    run("cmd_fallback", c, disable_sandbox=True)
tools._windows_bash = orig
print(f"[{leg}] profile(bash)={tools._terminal_profile(True)}")
run("bash_host", "more a.txt b.txt", disable_sandbox=True)
