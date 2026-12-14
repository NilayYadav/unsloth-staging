import os,time,subprocess
from studio.backend.utils import claude_desktop as cd
from studio.backend.utils import claude_desktop_platform as native
path=cd.app_path()
assert path
print("App",path)
def quit():
    if native.desktop_pids():
        cd.quit_app()
        cd.wait_for_exit(timeout=5)
        for pid in native.desktop_pids():
            subprocess.run(['taskkill','/F','/T','/PID',str(pid)],capture_output=True)
        time.sleep(2)
    assert not native.desktop_pids()
def run(env,hidden):
    flags=subprocess.CREATE_NO_WINDOW if hidden else 0
    check=subprocess.run(["powershell","-NoProfile","-Command","(Get-AppxPackage -Name Claude).PackageFamilyName"],env=env,capture_output=True,text=True,creationflags=flags,timeout=20)
    print("detected",check.returncode,check.stdout[:120],check.stderr[:450])
    cmd=native.windows_command(path)
    exe=subprocess.run(cmd,env=env,creationflags=flags,capture_output=True,text=True,timeout=25)
    print("launch",exe.returncode,exe.stdout[:120],exe.stderr[:450])
    time.sleep(5)
    print("pids",native.desktop_pids(),flush=True)
    quit()
print("original")
run(cd.launch_env(),True)
print("shell startfile")
package=subprocess.check_output(["powershell","-NoProfile","-Command","(Get-AppxPackage -Name Claude).PackageFamilyName"],text=True).strip()
try:
    os.startfile("shell:AppsFolder\\"+package+"!Claude")
    time.sleep(8)
    print("app id launch",native.desktop_pids())
except Exception as exc:
    print("startfile error",exc)
quit()
print("with Windows process variables")
env=cd.launch_env()
for k in ("PATHEXT","PROCESSOR_ARCHITECTURE","PROCESSOR_IDENTIFIER","ProgramFiles(x86)","ProgramW6432","OS","PSModulePath","PUBLIC","HOMEDRIVE","HOMEPATH","SystemDrive","USERDOMAIN"):
    if os.getenv(k):
        env[k]=os.getenv(k)
run(env,True)
print("without CREATE_NO_WINDOW")
run(cd.launch_env(),False)
