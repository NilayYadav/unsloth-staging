import json, subprocess, sys, threading, time
p = subprocess.Popen([sys.argv[1], "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
out = []
def rd():
    for line in p.stdout:
        out.append(line); print("<<", line.rstrip()[:600], flush=True)
threading.Thread(target=rd, daemon=True).start()
threading.Thread(target=lambda: [print("ERR", l.rstrip()[:300], flush=True) for l in p.stderr], daemon=True).start()
i = 0
def send(method, params=None, notify=False):
    global i
    msg = {"method": method}
    if params is not None: msg["params"] = params
    if not notify:
        i += 1; msg["id"] = i
    print(">>", json.dumps(msg)[:300], flush=True)
    p.stdin.write(json.dumps(msg) + "\n"); p.stdin.flush()
    return i
def wait(rid, t=60):
    end = time.time() + t
    while time.time() < end:
        for l in list(out):
            try: m = json.loads(l)
            except Exception: continue
            if m.get("id") == rid: return m
        time.sleep(0.2)
    return None
r = wait(send("initialize", {"clientInfo": {"name": "codex_desktop", "title": "ChatGPT", "version": "1"}}))
send("initialized", notify=True)
print("MODEL_LIST", json.dumps(wait(send("model/list", {}))), flush=True)
th = wait(send("thread/start", {}))
print("THREAD", json.dumps(th)[:800], flush=True)
tid = (th or {}).get("result", {}).get("thread", {}).get("id")
if tid:
    send("turn/start", {"threadId": tid, "input": [{"type": "text", "text": "Reply with PONG"}]})
    end = time.time() + 90
    while time.time() < end and not any("turn/completed" in l for l in out):
        time.sleep(0.5)
print("AGENT_TEXT_SEEN", any("PONG-FROM-UNSLOTH" in l for l in out), flush=True)
p.kill()
