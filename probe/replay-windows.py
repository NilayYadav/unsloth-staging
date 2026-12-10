"""Build the proposed fix and compare it to the shipped Windows x64 server.

Requires 64-bit Windows, Visual Studio 2022 C++ tools, CMake, Git, curl,
Python 3.11+, and Node.js 22.6+. Use --out to choose the evidence folder.
"""
import argparse
import ctypes
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TAG = "b13121-mix-284758d"
RELEASE = f"https://github.com/unslothai/llama.cpp/releases/download/{TAG}"
FIXTURES = "https://huggingface.co/ggml-org/stories15M_MOE/resolve/b6dd737497465570b5f5e962dbc9d9454ed1e0eb"
STUDIO = "https://raw.githubusercontent.com/unslothai/unsloth/95570ad93d2edb95f26675374bf827dd06435444"

FILES = [
    ("source.tgz", f"{RELEASE}/llama.cpp-source-{TAG}.tar.gz",
     "ae9db3441dcb2136e7c72c97b929b9b9147ee820546055dc96e7b92352501717"),
    ("stock.zip", f"{RELEASE}/app-{TAG}-windows-x64-cpu.zip",
     "77c63f1deec724851e2b7770430d91c7f6b01790718b065ee6a0b06f2dd1c095"),
    ("base.gguf", f"{FIXTURES}/stories15M_MOE-F16.gguf",
     "1240dfc1957df9f3550dd6c1d9e64b466fc2f452d8bc34bd4e45e1a1e2ca6055"),
    ("adapter.gguf", f"{FIXTURES}/moe_shakespeare15M.gguf",
     "d1e0617d7e10de960639d18a4620ec8c6bb56343f45692830d3634a1a3e1fe1a"),
    ("studio.mts", f"{STUDIO}/studio/frontend/src/features/model-picker/model-config/llama-extra-args.ts",
     "7b8b1c456789d56a13ca78d260d50d8a16fbd017cd064d21a04af5a6fbddc941"),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--studio-backend", type=Path, help="studio/backend from the v0.1.932-beta release")
    args = ap.parse_args()
    out = args.out.resolve()
    if sys.platform != "win32":
        ap.error("This replay requires a Windows host")
    out.mkdir(parents=True, exist_ok=True)
    # Keep Windows Error Reporting dialogs from blocking an unattended test.
    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002)
    with tempfile.TemporaryDirectory(prefix="lora22638-") as temporary:
        work = Path(temporary)
        for name, url, expected in FILES:
            target = work / name
            subprocess.run(["curl.exe", "-fsSL", "--retry", "2", url, "-o", target], check=True)
            with target.open("rb") as stream:
                actual = hashlib.file_digest(stream, "sha256").hexdigest()
            if actual != expected:
                raise ValueError(f"Checksum mismatch for {name}: {actual}")
            print(f"{name}: SHA-256 OK", flush=True)

        source, stock, build = (work / name for name in ("source", "stock", "build"))
        source.mkdir()
        subprocess.run(["tar.exe", "-xzf", work / "source.tgz", "-C", source, "--strip-components", "1"], check=True)
        with zipfile.ZipFile(work / "stock.zip") as archive:
            archive.extractall(stock)
        subprocess.run(["git", "-C", source, "apply", HERE / "fix.patch"], check=True)
        subprocess.run(["cmake", "-S", source, "-B", build, "-G", "Visual Studio 17 2022", "-A", "x64",
                        "-DGGML_NATIVE=OFF", "-DLLAMA_BUILD_UI=OFF", "-DLLAMA_BUILD_EXAMPLES=OFF",
                        "-DLLAMA_BUILD_TESTS=ON"], check=True)
        subprocess.run(["cmake", "--build", build, "--config", "Release", "--parallel", "4",
                        "--target", "llama-server", "llama-export-lora", "test-arg-parser"], check=True)
        binaries = next(build.rglob("llama-server.exe")).parent
        subprocess.run([sys.executable, HERE / "verify.py", "--stock", stock / "llama-server.exe",
                        "--fixed", binaries / "llama-server.exe", "--exporter", binaries / "llama-export-lora.exe",
                        "--model", work / "base.gguf", "--adapter", work / "adapter.gguf",
                        "--studio-parser", work / "studio.mts", "--out", out], check=True)
        if args.studio_backend:
            subprocess.run([sys.executable, HERE / "verify-studio-load.py", "--backend", args.studio_backend.resolve(),
                            "--stock", stock / "llama-server.exe", "--fixed", binaries / "llama-server.exe",
                            "--model", work / "base.gguf", "--adapter", work / "adapter.gguf",
                            "--studio-parser", work / "studio.mts", "--out", out], check=True)
        with (out / "parser-suite-patched.log").open("wb") as trace:
            subprocess.run([binaries / "test-arg-parser.exe"], stdout=trace,
                           stderr=subprocess.STDOUT, cwd=work, check=True, timeout=180)
        print(json.dumps({"status": "passed", "windows_build": sys.getwindowsversion().build,
                          "results": str(out / "results.json")}), flush=True)


if __name__ == "__main__":
    main()
