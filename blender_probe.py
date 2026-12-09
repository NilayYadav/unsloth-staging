import contextlib, io, os, shutil, socket, statistics, struct, subprocess, sys, threading, time
from pathlib import Path
import httpx, uvicorn
from fastapi import FastAPI, Request
from PIL import Image
sys.path.insert(0, str(Path(os.environ['PYTHONPATH'])/'routes'))
import editor_preview as ep
out = Path(os.environ['RUNNER_TEMP'])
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
    pair=client.post(api+'/sessions/blender').json()
    session_url=api+'/sessions/'+pair['id']
    env=dict(os.environ,PROBE_PAIRING=pair['pairing'], PROBE_ADAPTER_DIR=str(ep.ASSETS/'blender'), BLENDER_USER_RESOURCES=str(out/'blender-settings'))
    log=(out/'blender-native.log').open('w')
    proc=subprocess.Popen([str(tool),'--factory-startup','--window-geometry','40','40','1280','800','--python',str(Path(__file__).with_name('start_blender.py'))],env=env,stdout=log,stderr=log)
    try:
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
                            print('first frame',Image.open(io.BytesIO(frame)).size,round(now-started,2),'s',flush=True)
                        if now-stamps[0]>=4 and not sent:
                            print('orbit HTTP',client.post(session_url+'/input',json={'orbit_x':.22,'orbit_y':.1}).status_code,flush=True)
                            sent=True
                        last=frame
                if stamps and stamps[-1]-stamps[0]>=10: break
                if time.monotonic()-started>75: break
            if len(stamps)>1:
                intervals=[(b-a)*1000 for a,b in zip(stamps,stamps[1:])]
                print('frames',len(stamps),'elapsed',round(stamps[-1]-stamps[0],3),'fps',round(1000/statistics.mean(intervals),2),'p50_ms',round(statistics.median(intervals),2),'p95_ms',round(statistics.quantiles(intervals,n=100)[94],2),'mean_bytes',round(statistics.mean(sizes)),'image_changed',before!=last,flush=True)
            else: raise AssertionError(f'no native stream: {len(stamps)} frames, process {proc.poll()}')
            assert len(stamps)>=12 and sent and before != last
    finally:
        client.delete(session_url)
        if proc.poll() is None:
            proc.terminate()
            try: proc.wait(4)
            except subprocess.TimeoutExpired: proc.kill(); proc.wait()
        server.should_exit=True
        thread.join(3); log.close()
