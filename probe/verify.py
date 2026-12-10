"""Replay the before/after LoRA parser and inference checks (Python 3.11+, Node 22+)."""
import argparse
import filecmp
import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

def request(url, data=None):
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)

def run_server(exe, work, model, tokens, log, *, expect_failure=False):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    cmd = [str(exe), "-m", str(model), *tokens, "--host", "127.0.0.1", "--port", str(port),
           "-c", "256", "-np", "1", "-ngl", "0", "-t", "2"]
    with log.open("w") as stream:
        proc = subprocess.Popen(cmd, cwd=work, stdout=stream, stderr=subprocess.STDOUT)
        try:
            if expect_failure:
                code = proc.wait(timeout=30)
                err = next((line for line in log.read_text().splitlines()
                            if "error while handling argument" in line), "")
                assert code == 1 and "lora-scaled format: FNAME:SCALE" in err, (code, err)
                return {"argv": cmd, "exit": code, "error": err}
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(log.read_text())
                try:
                    if request(url + "/health").get("status") == "ok":
                        break
                except (OSError, urllib.error.URLError):
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("Server did not become healthy")
            adapters = request(url + "/lora-adapters")
            payload = {"prompt": "Look in thy glass", "n_predict": 8, "temperature": 0, "seed": 42}
            completion = request(url + "/completion", payload)
            assert completion["tokens_predicted"] == 8 and completion["content"].strip(), completion
            return {"argv": cmd, "health": "ok", "adapters": adapters,
                    "completion_request": payload, "completion": completion}
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("stock", "fixed", "exporter", "model", "adapter", "studio-parser", "out"):
        ap.add_argument("--" + name, required=True, type=Path)
    args = ap.parse_args()
    for name, value in vars(args).items():
        setattr(args, name, value.resolve())
    args.out.mkdir(parents=True, exist_ok=True)
    results = {"host": platform.platform(), "artifacts": {}, "parser": [], "servers": {}, "exports": {}}
    for name in ("stock", "fixed", "exporter", "model", "adapter", "studio_parser"):
        path = getattr(args, name)
        results["artifacts"][name] = {"path": str(path), "sha256": digest(path)}
    with tempfile.TemporaryDirectory(prefix="LoRA evidence ") as temp:
        work = Path(temp)
        windows = r"C:\Users\Test User\.unsloth\studio\loras\example.gguf"
        comma = r"D:\LoRA files\second,adapter.gguf"
        if os.name == "nt":
            windows = str(work / "drive adapter.gguf")
            comma = str(work / "second,adapter.gguf")
        for name in (windows, comma, "relative.gguf"):
            shutil.copyfile(args.adapter, work / name)
        forms = [f'--lora-scaled "{windows}:0.25"', f'--lora-scaled "{windows}":0.25']
        js = """const {parseExtraArgs} = await import(process.argv[1]);
console.log(JSON.stringify(process.argv.slice(2).map(text => parseExtraArgs(text).tokens)));"""
        parsed = json.loads(subprocess.check_output(["node", "--experimental-strip-types", "--input-type=module",
                            "-e", js, "--", args.studio_parser.as_uri(), *forms]))
        assert parsed[0] == parsed[1] == ["--lora-scaled", windows + ":0.25"]
        results["studio"] = [{"input": f, "argv": a} for f, a in zip(forms, parsed)]
        if os.name == "nt":
            results["windows_command_lines"] = []
            for binary, expected in ((args.stock, 1), (args.fixed, 0)):
                for form in forms:
                    command = subprocess.list2cmdline([str(binary)]) + " " + form + " --help"
                    # A string invokes CreateProcessW with these exact quote positions.
                    cp = subprocess.run(command, cwd=work, capture_output=True, timeout=30)
                    results["windows_command_lines"].append({"command": command, "exit": cp.returncode})
                    assert cp.returncode == expected, (command, cp.stderr)
                    assert (b"lora-scaled format: FNAME:SCALE" in cp.stderr) == bool(expected)
        csv = f'"{comma}:-0.5",relative.gguf:0'
        cases = [
            ("drive, whole quoted", parsed[0], 1, 0),
            ("drive, path quoted", parsed[1], 1, 0),
            ("relative, decimal", ["--lora-scaled", "relative.gguf:0.25"], 0, 0),
            ("unscaled drive path", ["--lora", windows], 0, 0),
            ("two adapters, quoted comma, negative and zero", ["--lora-scaled", csv], 1, 0),
            ("missing delimiter", ["--lora-scaled", "relative.gguf"], 1, 1),
            ("empty scale", ["--lora-scaled", "relative.gguf:"], 1, 1),
            ("nonnumeric scale", ["--lora-scaled", "relative.gguf:half"], 1, 1),
            ("absolute drive path without spaces or quotes", ["--lora-scaled", r"C:\loras\adapter.gguf:0.25"], 1, 0),
            ("drive path with forward slashes", ["--lora-scaled", "D:/loras/adapter.gguf:0.25"], 1, 0),
            ("colon inside a POSIX filename", ["--lora-scaled", "/tmp/name:part.gguf:0.25"], 1, 0),
            ("UNC path with spaces", ["--lora-scaled", r"\\host\share\my adapter.gguf:0.25"], 0, 0),
            ("absolute POSIX path and zero", ["--lora-scaled", "/tmp/a.gguf:0"], 0, 0),
            ("scientific notation", ["--lora-scaled", "relative.gguf:2.5e-1"], 0, 0),
            ("repeated flags", ["--lora-scaled", "a.gguf:0.25", "--lora-scaled", "b.gguf:-0.5"], 0, 0),
            ("scaled and unscaled flags together", ["--lora", "a.gguf", "--lora-scaled", "b.gguf:0.25"], 0, 0),
            ("relative CSV list", ["--lora-scaled", "a.gguf:1,b.gguf:0.25"], 0, 0),
            ("empty filename at parse time", ["--lora-scaled", ":0.25"], 0, 0),
            ("legacy two-token form on this build", ["--lora-scaled", "relative.gguf", "0.25"], 1, 1),
            ("out of float range", ["--lora-scaled", "relative.gguf:1e9999"], 1, 1),
        ]
        for name, tokens, old, new in cases:
            record = {"case": name, "tokens": tokens}
            for label, exe, expected in (("stock", args.stock, old), ("fixed", args.fixed, new)):
                cmd = [str(exe), *tokens, "--help"]
                cp = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=30)
                record[label] = {"exit": cp.returncode, "stderr": cp.stderr[:1400]}
                assert cp.returncode == expected, record
            if old == new == 1:
                def diagnostic(label):
                    return next(line for line in record[label]["stderr"].splitlines() if "error while handling" in line)
                assert diagnostic("stock") == diagnostic("fixed"), record
            results["parser"].append(record)
        launches = [
            ("stock-drive", args.stock, parsed[0], None),
            ("stock-relative", args.stock, ["--lora-scaled", "relative.gguf:0.25"], [("relative.gguf", 0.25)]),
            ("fixed-drive", args.fixed, parsed[0], [(windows, 0.25)]),
            ("fixed-drive-path-quoted", args.fixed, parsed[1], [(windows, 0.25)]),
            ("fixed-relative", args.fixed, ["--lora-scaled", "relative.gguf:0.25"], [("relative.gguf", 0.25)]),
            ("fixed-unscaled", args.fixed, ["--lora", windows], [(windows, 1.0)]),
            ("fixed-two", args.fixed, ["--lora-scaled", csv], [(comma, -0.5), ("relative.gguf", 0.0)]),
        ]
        for name, exe, tokens, expected in launches:
            res = run_server(exe, work, args.model, tokens, args.out / (name + ".log"),
                             expect_failure=expected is None)
            save(args.out / (name + ".json"), res)
            if expected is None:
                results["servers"][name] = {"exit": res["exit"], "error": res["error"]}
                continue
            actual = [(row["path"], row["scale"]) for row in res["adapters"]]
            assert actual == expected, (name, actual, expected)
            results["servers"][name] = {"adapters": actual, "content": res["completion"]["content"]}
        reference = results["servers"]["stock-relative"]["content"]
        assert all(results["servers"][name]["content"] == reference
                   for name in ("fixed-drive", "fixed-drive-path-quoted", "fixed-relative"))
        assert results["servers"]["fixed-unscaled"]["content"] != reference
        for name, tokens in (("drive-quarter", parsed[0]), ("relative-quarter", ["--lora-scaled", "relative.gguf:0.25"]),
                             ("relative-full", ["--lora", "relative.gguf"])):
            target = work / (name + ".out.gguf")
            cmd = [str(args.exporter), "-m", str(args.model), *tokens, "-o", str(target)]
            with (args.out / (name + ".log")).open("w") as trace:
                subprocess.run(cmd, cwd=work, stdout=trace, stderr=subprocess.STDOUT, check=True, timeout=90)
            results["exports"][name] = {"argv": cmd, "bytes": target.stat().st_size, "sha256": digest(target)}
        exports = results["exports"]
        assert exports["drive-quarter"]["sha256"] == exports["relative-quarter"]["sha256"]
        assert exports["drive-quarter"]["sha256"] != exports["relative-full"]["sha256"]
        assert filecmp.cmp(work / "drive-quarter.out.gguf", work / "relative-quarter.out.gguf", shallow=False)
        results["quarter_scale_exports_byte_identical"] = True
    save(args.out / "results.json", results)
    print(f'PASS: {len(cases)} paired argument cases, {len(launches)} server launches, 3 exports')

if __name__ == "__main__":
    main()
