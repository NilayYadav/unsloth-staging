import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
LOG = open(sys.argv[2], "a", buffering=1)
def ev(t, d):
    d["type"] = t
    return f"event: {t}\ndata: {json.dumps(d)}\n\n".encode()
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _log(self, body=b""):
        LOG.write(json.dumps({"method": self.command, "path": self.path, "auth": self.headers.get("Authorization"), "ua": self.headers.get("User-Agent"), "originator": self.headers.get("originator"), "body": body[:400].decode("utf-8", "replace")}) + "\n")
    def do_GET(self):
        self._log()
        b = json.dumps({"object": "list", "data": [{"id": "unsloth/Qwen3-0.6B-GGUF", "object": "model"}], "models": []}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        self._log(body)
        if not self.path.endswith("/responses"):
            self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        item = {"type": "message", "id": "m1", "role": "assistant", "content": [{"type": "output_text", "text": "PONG-FROM-UNSLOTH"}]}
        self.wfile.write(ev("response.created", {"response": {"id": "r1"}}))
        self.wfile.write(ev("response.output_item.added", {"output_index": 0, "item": {**item, "content": []}}))
        self.wfile.write(ev("response.output_text.delta", {"delta": "PONG-FROM-UNSLOTH", "item_id": "m1", "output_index": 0, "content_index": 0}))
        self.wfile.write(ev("response.output_item.done", {"output_index": 0, "item": item}))
        self.wfile.write(ev("response.completed", {"response": {"id": "r1", "usage": {"input_tokens": 1, "input_tokens_details": None, "output_tokens": 1, "output_tokens_details": None, "total_tokens": 2}}}))
        self.wfile.flush()
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
