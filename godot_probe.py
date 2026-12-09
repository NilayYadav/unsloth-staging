import contextlib, io, os, shutil, socket, statistics, struct, subprocess, sys, threading, time
from pathlib import Path
import httpx, uvicorn
from fastapi import FastAPI, Request
from PIL import Image
import importlib.util
spec=importlib.util.spec_from_file_location('probe_editor_preview',Path(os.environ['PYTHONPATH'])/'routes/editor_preview.py')
ep=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=ep
spec.loader.exec_module(ep)
out = Path(os.environ['RUNNER_TEMP'])
project = out/'scene'
project.mkdir(exist_ok=True)
addons = project/'addons'/'unsloth_preview'
shutil.copytree(ep.ASSETS/'godot'/'addons'/'unsloth_preview', addons, dirs_exist_ok=True)
(addons/'plugin.cfg').write_text((addons/'plugin.cfg').read_text().replace('"preview.gd"', '"probe.gd"'))
(addons/'probe.gd').write_text('''@tool
extends "preview.gd"
func _enter_tree() -> void:
    super._enter_tree()
    call_deferred("begin_probe")

func begin_probe() -> void:
    EditorInterface.set_main_screen_editor("3D")
    connect_preview(OS.get_environment("PROBE_PAIRING"))
''')
(project/'project.godot').write_text('''config_version=5
[application]
config/name="Temporary editor preview measurement"
[editor_plugins]
enabled=PackedStringArray("res://addons/unsloth_preview/plugin.cfg")
[rendering]
renderer/rendering_method="gl_compatibility"
''')
(project/'probe.tscn').write_text('''[gd_scene load_steps=2 format=3]
[sub_resource type="BoxMesh" id="Box"]
[node name="Probe" type="Node3D"]
[node name="Box" type="MeshInstance3D" parent="."]
mesh = SubResource("Box")
''')
app=FastAPI()
app.include_router(ep.router, prefix='/api/editor-preview')
def local_test_user(request:Request):
    ep.require_local(request)
    return 'local-test'
app.dependency_overrides[ep.preview_user]=local_test_user
sock=socket.socket()
sock.bind(('127.0.0.1',0))
port=sock.getsockname()[1]
api=f'http://127.0.0.1:{port}/api/editor-preview'
server=uvicorn.Server(uvicorn.Config(app, log_level='warning',access_log=False))
thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True)
thread.start()
while not server.started: time.sleep(.02)
tool=Path(os.environ['EDITOR_BIN'])
with httpx.Client(timeout=25,trust_env=False) as client:
    pair=client.post(api+'/sessions/godot').json()
    session_url=api+'/sessions/'+pair['id']
    env=dict(os.environ,PROBE_PAIRING=pair['pairing'])
    log=(out/'godot-native.log').open('w')
    proc=subprocess.Popen([str(tool),'--editor','--single-window','--resolution','1280x800','--path',str(project), 'res://probe.tscn'],env=env,stdout=log,stderr=log)
    running=threading.Event()
    def orbit():
        with httpx.Client(timeout=2,trust_env=False) as control:
            for k in range(150):
                if running.is_set(): return
                control.post(session_url+'/input',json={'orbit_x':.012})
                running.wait(.05)
    def cpu_seconds():
        values=Path('/proc/'+str(proc.pid)+'/stat').read_text().rsplit(')',1)[1].split()
        return (int(values[11])+int(values[12]))/os.sysconf('SC_CLK_TCK')
    try:
        for _ in range(180):
            if app.state.editor_previews[pair['id']].instance or proc.poll() is not None: break
            time.sleep(.25)
        if proc.poll() is not None: raise RuntimeError('Editor failed to start: '+str(proc.returncode))
        assert app.state.editor_previews[pair['id']].instance, 'Editor never paired'
        time.sleep(2)
        baseline=cpu_seconds()
        time.sleep(3)
        print('CPU when paired with viewer closed, core equivalents',round((cpu_seconds()-baseline)/3,2),flush=True)
        with client.stream('GET',session_url+'/frames') as resp:
            resp.raise_for_status()
            buf=bytearray()
            stamps=[]
            started=time.monotonic()
            sent=False
            sizes=[]; before=None; last=None
            for chunk in resp.iter_bytes():
                buf.extend(chunk)
                while len(buf)>=4:
                    size=struct.unpack_from('>I',buf)[0]
                    if len(buf)<size+4: break
                    frame=bytes(buf[4:4+size]); del buf[:4+size]
                    if size:
                        now=time.monotonic()
                        stamps.append(now); sizes.append(size)
                        if len(stamps)==1:
                            before=frame
                            cpu_start=cpu_seconds()
                            print('first frame',Image.open(io.BytesIO(frame)).size,round(now-started,2),'s',flush=True)
                        if now-stamps[0]>=4 and not sent:
                            print('orbit HTTP',client.post(session_url+'/input',json={'orbit_x':.22,'orbit_y':.1}).status_code,flush=True)
                            sent=True
                            threading.Thread(target=orbit,daemon=True).start()
                        last=frame
                if stamps and stamps[-1]-stamps[0]>=10: break
                if time.monotonic()-started>75: break
            if len(stamps)>1:
                cpu_end=cpu_seconds()
                if sent:
                    motion=[t for t in stamps if t>=stamps[0]+4.5]
                    if len(motion)>1: print('sustained orbit fps',round((len(motion)-1)/(motion[-1]-motion[0]),1),flush=True)
                print('CPU during preview, core equivalents',round((cpu_end-cpu_start)/(stamps[-1]-stamps[0]),2),flush=True)
                intervals=[(b-a)*1000 for a,b in zip(stamps,stamps[1:])]
                print('frames',len(stamps),'elapsed',round(stamps[-1]-stamps[0],3),'fps',round(1000/statistics.mean(intervals),2),'p50_ms',round(statistics.median(intervals),2),'p95_ms',round(statistics.quantiles(intervals,n=100)[94],2),'mean_bytes',round(statistics.mean(sizes)),'image_changed',before!=last,flush=True)
            else: raise AssertionError(f'no native stream: {len(stamps)} frames, process {proc.poll()}')
            assert len(stamps)>=12 and sent and before != last
    finally:
        running.set()
        client.delete(session_url)
        if proc.poll() is None:
            proc.terminate()
            try: proc.wait(4)
            except subprocess.TimeoutExpired: proc.kill(); proc.wait()
        server.should_exit=True
        thread.join(3); log.close()
