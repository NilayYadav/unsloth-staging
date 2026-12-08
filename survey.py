import json, os, re, shutil, sys, time
from pathlib import Path
tree, profile, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, str(Path(tree) / "studio" / "backend"))
os.chdir(Path(tree) / "studio" / "backend")
from core.inference import tools, mxc_runtime
src = Path(os.environ["UNSLOTH_MXC_NATIVE_PACKAGE"]); dst = mxc_runtime._installed_package_root()
dst.parent.mkdir(parents=True, exist_ok=True); shutil.copytree(src, dst, dirs_exist_ok=True)
tools._windows_bash = lambda: None
cmds = [c for c in Path(sys.argv[4]).read_text().splitlines() if c.strip()]
kw = {"tool_execution_mode": "required"} if profile == "cmd_isolated" else {"disable_sandbox": True}
prof = tools._terminal_profile(profile != "cmd_isolated")
assert prof == profile, prof
res = {}
for i, c in enumerate(cmds):
    session = f"__LOCALID_sv_{profile}_{i}"
    wd = Path(tools._get_workdir(session))
    for n in ("a", "b"):
        (wd / f"{n}.txt").write_text("".join(f"{n} line {k}\n" for k in range(3)))
    (wd / "x.one").write_text("one\n"); (wd / "a b.txt").write_text("spaced\n")
    (wd / "sub").mkdir(exist_ok=True); (wd / "sub" / "s.txt").write_text("s\n")
    (wd / "sub2").mkdir(exist_ok=True); (wd / "sub2" / "t.txt").write_text("t\n")
    t = time.time()
    try:
        r = tools._bash_exec(c, None, 8, session, **kw)
    except Exception as e:
        r = f"EXC {type(e).__name__}: {e}"
    dt = time.time() - t
    norm = r.replace(str(wd), "<WD>").replace(str(wd).replace("\\", "/"), "<WD>")
    norm = re.sub(r"__LOCALID_sv_\w+", "<S>", norm)
    res[c] = {"secs": round(dt, 2), "out": norm, "hang": "timed out" in r, "refused": "waits for a key press" in r}
    print(f"{profile} {i} {dt:.1f}s hang={res[c]['hang']} refused={res[c]['refused']} {c!r}", flush=True)
Path(out_path).write_text(json.dumps(res, indent=1))
