import sys, json
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from unsloth_cli.commands import start as s
base = sys.argv[2]
entry = {"id": "unsloth/Qwen3-0.6B-GGUF", "context_length": 32768}
t = s._codex_app_target()
print("app target:", t)
text, _ = s._codex_app_build(None, base, "sk-unsloth-TESTKEY", entry, None)
t.path.parent.mkdir(parents=True, exist_ok=True)
t.path.write_text(text)
t.path.with_name(s._CODEX_APP_CATALOG).write_text(json.dumps(s._codex_model_catalog(entry, "list"), indent=2) + "\n")
print(text)
