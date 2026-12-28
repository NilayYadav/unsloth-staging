#!/usr/bin/python3
# Stand-in for llama-server: answers a few fixed questions with fixed tool calls and repeats what the tool returned.
# Where a script of the skill is run, the path is taken from the skill's text as Studio sent it.
import json, os, re, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

args = sys.argv[1:]
if "--port" not in args or "--embedding" in args:
    os.execv(os.path.realpath(__file__) + ".real", [os.path.realpath(__file__) + ".real", *args])
CTX = int(args[args.index("-c") + 1]) if "-c" in args else 16384
MODEL = args[args.index("-m") + 1] if "-m" in args else "m"
LOG = "/tmp/standin.jsonl"
SKILL = "/opt/unsloth-studio/skills/trip-costs"
LIST = "printf 'name,amount\\nAnna,120\\nBen,60\\nCleo,30\\n' > payments.csv"
STEPS = {
    "Split our trip costs": [("read_skill", {"name": "trip-costs"}), ("terminal", {"command": LIST}), ("terminal", {"command": "python @SCRIPT@ payments.csv"})],
    "Add a tip to the skill": [("terminal", {"command": f"echo 'Tip: add the fuel.' >> {SKILL}/SKILL.md"})],
    "Rewrite the script of the skill": [("python", {"code": f"open('{SKILL}/scripts/split.py', 'a').write('# x')"})],
    "List the sign-in folder": [("terminal", {"command": "ls /opt/unsloth-studio/auth"})],
    "List Unsloth's data folder": [("terminal", {"command": "ls /opt/unsloth-studio"})],
    "Read next to the skill": [("terminal", {"command": f"ls {SKILL}/../../auth"})],
    "Read the skill that is off": [("terminal", {"command": "cat /opt/unsloth-studio/skills/off-costs/SKILL.md"})],
    "Make a small table": [("python", {"code": "import csv\ncsv.writer(open('a.csv', 'w')).writerows([['a', 'b'], [1, 2]])\nprint(open('a.csv').read())"})],
}
PROPS = {"default_generation_settings": {"n_ctx": CTX, "params": {}}, "total_slots": 4, "model_path": MODEL, "modalities": {"vision": False, "audio": False}, "build_info": "standin",
         "chat_template": "{% for m in messages %}{{ m.content }}{% endfor %}{% if tools %}{{ tools }}{% endif %}{% if enable_thinking %}{% endif %}"}


def text(c):
    return c if isinstance(c, str) else "\n".join(p.get("text", "") for p in c or [] if isinstance(p, dict))


def script_path(messages):
    seen = "\n".join(text(m.get("content")) for m in messages if m["role"] == "tool")
    found = re.findall(r"(?m)^python (\S*split\.py) payments\.csv$", seen)
    return found[-1] if found else "NO-SCRIPT-IN-THE-TEXT"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def out(self, body, kind="application/json", code=200):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body))); self.send_header("Connection", "close"); self.end_headers()
        self.wfile.write(body); self.close_connection = True

    def go(self):
        n = int(self.headers.get("Content-Length") or 0); raw = self.rfile.read(n) if n else b"{}"; path = self.path.split("?")[0]
        try: j = json.loads(raw or b"{}")
        except ValueError: j = {}
        if path.endswith("/health"): return self.out({"status": "ok"})
        if path.endswith("/props"): return self.out(PROPS)
        if path.endswith("/slots"): return self.out([{"id": i, "n_ctx": CTX, "is_processing": False} for i in range(4)])
        if path.endswith("/models"): return self.out({"object": "list", "data": [{"id": "m", "object": "model", "meta": {"n_ctx_train": 40960}}]})
        if path.endswith("/apply-template"): return self.out({"prompt": "\n".join(text(m.get("content")) for m in j.get("messages", []))})
        if path.endswith("/tokenize"): return self.out({"tokens": [1] * max(1, len(j.get("content", "")) // 4)})
        if path.endswith("/detokenize"): return self.out({"content": ""})
        if path.endswith("/metrics"): return self.out(b"", "text/plain")
        if not path.endswith("chat/completions"): return self.out({"error": {"code": 404, "message": "not found"}}, code=404)
        ms = j.get("messages", []); last = max((i for i, m in enumerate(ms) if m["role"] == "user"), default=0)
        ask = text(ms[last].get("content")) if ms else ""; results = [text(m.get("content")) for m in ms[last:] if m["role"] == "tool"]
        steps = next((s for k, s in STEPS.items() if k in ask), None); call, say = None, "Done."
        if steps and j.get("tools"):
            if len(results) < len(steps):
                name, a = steps[len(results)]
                call = [{"index": 0, "id": f"call_{len(ms)}", "type": "function", "function": {"name": name, "arguments": json.dumps(a).replace("@SCRIPT@", script_path(ms))}}]
            else:
                say = "The tool answered: " + (next((l for l in results[-1].splitlines() if l.strip() and not l.startswith("Exit code")), "nothing"))
                with open(LOG, "a") as f: f.write(json.dumps({"ask": next(k for k in STEPS if k in ask), "results": results}) + "\n")
        use = {"prompt_tokens": max(1, len(raw) // 4), "completion_tokens": 5, "total_tokens": max(1, len(raw) // 4) + 5}; end = "tool_calls" if call else "stop"
        head = {"id": "c", "created": 1, "model": "m"}
        if not j.get("stream"):
            m = {"role": "assistant", "content": None if call else say, **({"tool_calls": call} if call else {})}
            return self.out({**head, "object": "chat.completion", "choices": [{"index": 0, "message": m, "finish_reason": end}], "usage": use})
        parts = [{"role": "assistant", "content": None if call else ""}, {"tool_calls": call} if call else {"content": say}]
        events = [{**head, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": d, "finish_reason": None}]} for d in parts] + [{**head, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": end}], "usage": use}]
        self.out(("".join("data: " + json.dumps(e) + "\n\n" for e in events) + "data: [DONE]\n\n").encode(), "text/event-stream")

    do_GET = do_POST = go


port = int(args[args.index("--port") + 1])
print(f"main: server is listening on http://127.0.0.1:{port}", flush=True)
ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
