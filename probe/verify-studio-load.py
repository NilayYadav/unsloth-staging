"""Exercise the released Studio GGUF launcher with a shipped and a patched server."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("backend", "stock", "fixed", "model", "adapter", "studio-parser", "out"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--work-dir", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.work_dir is None:
        # The Studio process owns open database handles until exit on Windows.
        with tempfile.TemporaryDirectory(prefix="Studio LoRA ") as root:
            subprocess.run([sys.executable, __file__, *sys.argv[1:], "--work-dir", root], check=True)
        return
    for name, value in vars(args).items():
        setattr(args, name, value.resolve())
    args.out.mkdir(parents=True, exist_ok=True)
    root = args.work_dir
    old_cwd = Path.cwd()
    os.chdir(root)
    try:
        os.environ.update(UNSLOTH_STUDIO_HOME=str(root/"state"), UNSLOTH_HOME=str(root/"data"),
                          UNSLOTH_STUDIO_PROJECTS_HOME=str(root/"projects"),
                          UNSLOTH_STUDIO_DOCUMENTS_HOME=str(root/"docs"), HF_HUB_OFFLINE="1",
                          HF_HUB_DISABLE_TELEMETRY="1", UNSLOTH_ALLOW_CPU="1", UNSLOTH_IS_PRESENT="1")
        sys.path.insert(0, str(args.backend))
        from core.inference.llama_cpp import GgufLoadIntent, LlamaCppBackend
        from core.inference.llama_server_args import validate_extra_args
        path = str(root/"adapter file.gguf") if os.name == "nt" else r"C:\Users\Test User\.unsloth\studio\loras\example.gguf"
        shutil.copyfile(args.adapter, path)
        forms = [f'--lora-scaled "{path}:0.25"', f'--lora-scaled "{path}":0.25']
        js = 'const {parseExtraArgs}=await import(process.argv[1]); console.log(JSON.stringify(process.argv.slice(2).map(s=>parseExtraArgs(s).tokens)));'
        parsed = json.loads(subprocess.check_output(["node", "--experimental-strip-types", "--input-type=module",
                            "-e", js, "--", args.studio_parser.as_uri(), *forms]))
        assert parsed[0] == parsed[1]
        tokens = validate_extra_args(parsed[0])
        assert tokens == ["--lora-scaled", path + ":0.25"]
        result = {"studio":"v0.1.932-beta", "platform":sys.platform, "validated_argv":tokens}
        for label, exe in [("stock", args.stock), ("patched", args.fixed)]:
            os.environ["LLAMA_SERVER_PATH"] = str(exe)
            backend = LlamaCppBackend(manages_processes=False)
            intent = GgufLoadIntent(model_identifier="stories15M_MOE", gguf_path=str(args.model),
                                    gpu_memory_mode="manual", gpu_layers=0, n_ctx=256,
                                    n_threads=2, extra_args=tuple(tokens))
            try:
                try:
                    loaded = backend.load_model(intent)
                except Exception as error:
                    result[label] = {"exception":type(error).__name__, "error":str(error)}
                    if label != "stock" or "lora-scaled format: FNAME:SCALE" not in str(error):
                        raise
                else:
                    assert label == "patched" and loaded and backend.is_loaded
                    cmd = backend._launched_argv
                    offset = cmd.index("--lora-scaled")
                    assert cmd[offset:offset+2] == tokens
                    def request(route, payload=None):
                        data = None if payload is None else json.dumps(payload).encode()
                        headers = {"Content-Type":"application/json", **(backend._auth_headers or {})}
                        req = urllib.request.Request(f"http://127.0.0.1:{backend._port}{route}",data=data,headers=headers)
                        with urllib.request.urlopen(req, timeout=30) as response:
                            return json.load(response)
                    adapters = request("/lora-adapters")
                    reply = request("/completion", {"prompt":"Look in thy glass", "n_predict":8, "temperature":0, "seed":42})
                    assert [(v["path"],v["scale"]) for v in adapters] == [(path,0.25)]
                    assert reply["tokens_predicted"] == 8 and reply["content"].strip()
                    result[label] = {"launched_exe":Path(cmd[0]).name,"adapter_argv":cmd[offset:offset+2],
                                     "adapter":adapters[0],"content":reply["content"],"tokens":reply["tokens_predicted"]}
            finally:
                backend.unload_model()
        (args.out/"studio-backend.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    finally:
        os.chdir(old_cwd)
    print("PASS: reported Studio error on the shipped child; scale 0.25 and completion on the patched child")

if __name__ == "__main__":
    main()
