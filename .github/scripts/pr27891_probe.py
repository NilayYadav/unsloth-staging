"""Real Studio, real MossFormer2 file: ask the API for the only downloaded audio file, on main and on the PR."""
import json, math, os, platform, secrets, shutil, signal, struct, subprocess, sys, time, wave
import urllib.error, urllib.request
from pathlib import Path

HOME, BASE, HEAD = Path(os.environ["UNSLOTH_STUDIO_HOME"]).resolve(), Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
WIN = os.name == "nt"
PY = HOME / "unsloth_studio" / ("Scripts/python.exe" if WIN else "bin/python")
TMP = Path(os.environ["RUNNER_TEMP"]).resolve() / "probe"
FOLDER = "audio-cpp/audio.cpp-gguf/MossFormer2-GGUF"
WANTED = "mossformer2-ss-16k-f16.gguf"
PW = secrets.token_urlsafe(18)


def clip():
    path = TMP / "in.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(i * .17) * (1 + math.sin(i * .0009)) / 2)) for i in range(16000)))
    return path.read_bytes()


class Studio:
    def __init__(self, side, src, port):
        self.side, self.base, self.token = side, f"http://127.0.0.1:{port}", None
        root = TMP / side
        self.hf, home = root / "hf", root / "studio"
        home.mkdir(parents=True); self.hf.mkdir()
        env = {**os.environ, "UNSLOTH_STUDIO_HOME": str(home), "HF_HOME": str(self.hf), "UNSLOTH_STUDIO_PASSWORD": PW,
               "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}
        if sys.platform == "darwin":
            env["UNSLOTH_AUDIO_CPP_BACKEND"] = "cpu"  # the hosted Mac's virtual GPU crashes the audio runtime
        subprocess.run([str(PY), str(src / "studio/install_audio_cpp_prebuilt.py"), "--install-dir", str(home / "audio.cpp")], env=env, check=True, stdout=subprocess.DEVNULL)
        subprocess.run([str(PY), "-c", f"from huggingface_hub import hf_hub_download as d; d('audio-cpp/audio.cpp-gguf','MossFormer2-GGUF/{WANTED}')"], env=env, check=True)
        self.log = open(root / "studio.log", "w", encoding="utf-8")
        front = HEAD / "studio/frontend/dist"
        self.proc = subprocess.Popen([str(PY), "run.py", "--port", str(port), "--no-cloudflare", "--frontend", str(front)], cwd=src / "studio/backend", env=env,
                                     stdout=self.log, stderr=subprocess.STDOUT, **({} if WIN else {"start_new_session": True}))
        for _ in range(180):
            try:
                if self.call("GET", "/api/health")[0] == 200: break
            except OSError: pass
            if self.proc.poll() is not None: self.die("Studio exited during start")
            time.sleep(2)
        else: self.die("Studio never became healthy")
        status, body = self.call("POST", "/api/auth/login", {"username": "unsloth", "password": PW})
        if status != 200: self.die(f"login failed {status}")
        self.token = body["access_token"]
        self.call("PUT", "/api/settings/openai-auto-switch", {"enabled": True})

    def die(self, why):
        self.log.flush()
        print(f"SETUP FAILURE [{self.side}] {why}\n" + Path(self.log.name).read_text(encoding="utf-8", errors="replace").replace(PW, "***")[-3500:], flush=True)
        self.stop(); sys.exit(2)

    def call(self, method, path, body=None, raw=None, ctype="application/json"):
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": ctype, **({"Authorization": f"Bearer {self.token}"} if self.token else {})}
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + path, data, headers, method=method), timeout=1200) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(errors="replace")[:400]

    def files(self):
        return sorted({p.name for p in self.hf.rglob("*.gguf")})

    def ask(self, name, audio):
        for tail in ("", ":ss-16k/F16", ":sr-48k/F16", ":F16"):
            self.call("POST", "/api/inference/unload", {"model_path": FOLDER + tail})
        status, up = self.call("POST", "/api/inference/audio/inputs?name=in.wav", raw=audio, ctype="audio/wav")
        if status not in (200, 201): self.die(f"upload failed {status} {up}")
        status, body = self.call("POST", "/v1/audio/run", {"workflow": "separate", "model": name, "inputs": {"source": {"input_id": up["id"]}}})
        if status != 200: self.die(f"run failed {status} {body}")
        loaded = self.call("GET", "/api/inference/status")[1].get("gguf_variant")
        return loaded, [c["role"] for c in body["clips"]]

    def stop(self):
        if self.proc.poll() is None:
            if WIN: subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)], stdout=subprocess.DEVNULL)
            else: os.killpg(self.proc.pid, signal.SIGTERM)
            try: self.proc.wait(30)
            except subprocess.TimeoutExpired: self.proc.kill()
        self.log.close()


shutil.rmtree(TMP, ignore_errors=True); TMP.mkdir(parents=True)
audio, seen = clip(), {}
for port, (side, src) in zip((18931, 18932), (("main", BASE), ("PR", HEAD))):
    studio = Studio(side, src, port)
    before = studio.files()
    by_name = studio.ask(f"{FOLDER}/{WANTED}", audio)
    by_folder = studio.ask(FOLDER, audio)
    extra = sorted(set(studio.files()) - set(before))
    seen[side] = (by_name, by_folder, extra)
    print(f"RESULT {platform.system()} {platform.machine()} [{side}] asked {WANTED}: loaded {by_name[0]}, clips {by_name[1]} | folder only: loaded {by_folder[0]} | extra downloads {extra or 'none'}", flush=True)
    studio.stop()
right = ("ss-16k/F16", ["speaker_1", "speaker_2"])
ok_main = seen["main"][0][0] == "sr-48k/F16" and seen["main"][2] == ["mossformer2-sr-48k-f16.gguf"]
ok_pr = seen["PR"][0] == right and seen["PR"][1] == right and not seen["PR"][2]
print(("PASS" if ok_main else "FAIL") + " main shows the bug: another model runs and is downloaded")
print(("PASS" if ok_pr else "FAIL") + " the PR runs the requested file and downloads nothing else")
sys.exit(0 if ok_main and ok_pr else 1)
