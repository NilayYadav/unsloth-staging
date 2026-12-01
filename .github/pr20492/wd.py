import json, urllib.request, base64, time, sys
class WD:
    def __init__(self, url="http://127.0.0.1:4444"):
        self.url = url; self.sid = None
    def req(self, method, path, body=None, timeout=300):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.url + path, data=data, method=method, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(r, timeout=timeout) as f: return json.loads(f.read() or b"{}")
    def start(self, app, args=None, env=None):
        opts = {"application": app}
        if args: opts["args"] = args
        caps = {"capabilities": {"alwaysMatch": {"tauri:options": opts}}}
        v = self.req("POST", "/session", caps)["value"]; self.sid = v["sessionId"]; return v
    def s(self, method, path, body=None, timeout=300):
        return self.req(method, f"/session/{self.sid}{path}", body, timeout)["value"]
    def js(self, script, *args, timeout=300):
        return self.s("POST", "/execute/sync", {"script": script, "args": list(args)}, timeout)
    def shot(self, path):
        open(path, "wb").write(base64.b64decode(self.s("GET", "/screenshot")))
    def find(self, using, value):
        return self.s("POST", "/element", {"using": using, "value": value})
    def finds(self, using, value):
        return self.s("POST", "/elements", {"using": using, "value": value})
    def click(self, el):
        eid = list(el.values())[0]; return self.s("POST", f"/element/{eid}/click", {})
    def type(self, el, text):
        eid = list(el.values())[0]; return self.s("POST", f"/element/{eid}/value", {"text": text})
    def quit(self):
        try: self.req("DELETE", f"/session/{self.sid}")
        except Exception: pass
