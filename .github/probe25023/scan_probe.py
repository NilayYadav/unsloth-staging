"""Starts the real Studio backend of one checkout, logs in, and drives the custom-folder HTTP APIs."""

import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request

APIS = {"models": "/api/models/scan-folders", "hub": "/api/hub/scan-folders"}


def emit(kind, **data):
    print(f"PROBE {kind} " + json.dumps(data, ensure_ascii=True, default=str), flush=True)


class Studio:
    api_only = True

    def __init__(self, arm, repo, home, port, env=None):
        self.arm, self.repo, self.home, self.port, self.extra = arm, repo, home, port, env or {}
        self.base = f"http://127.0.0.1:{port}"
        self.token = None
        self.password = None

    def start(self):
        env = dict(os.environ, UNSLOTH_STUDIO_HOME=self.home, PYTHONUTF8="1",
                   PYTHONPATH=os.pathsep.join(filter(None, [self.repo, os.environ.get("PROBE_PYTHONPATH")])),
                   PYTHONUNBUFFERED="1", UNSLOTH_SKIP_AUTOSTART="1", **self.extra)
        os.makedirs(self.home, exist_ok=True)
        self.logpath = self.home.rstrip("/\\") + f"-{self.arm}.log"
        self.log = open(self.logpath, "ab")
        backend = os.path.join(self.repo, "studio", "backend")
        self.proc = subprocess.Popen(
            [os.environ.get("STUDIO_PY", sys.executable), "run.py", "--host", "127.0.0.1", "--port", str(self.port), *(["--api-only"] if self.api_only else [])],
            cwd=backend, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(240):
            try:
                with urllib.request.urlopen(self.base + "/api/health", timeout=3) as r:
                    if r.status == 200:
                        break
            except Exception:
                pass
            if self.proc.poll() is not None:
                break
            time.sleep(1)
        else:
            self.fail("backend did not answer /api/health")
        if self.proc.poll() is not None:
            self.fail(f"backend exited {self.proc.returncode}")
        if self.password is None:
            with open(os.path.join(self.home, "auth", ".bootstrap_password"), encoding="utf-8") as f:
                first = f.read().strip()
            self.login(first)
            new = "Aa1!" + secrets.token_urlsafe(18)
            status, _ = self.req("POST", "/api/auth/change-password",
                                 {"current_password": first, "new_password": new})
            if status != 200:
                self.fail(f"change-password {status}")
            self.password = new
        self.login(self.password)
        emit("started", arm=self.arm, home=self.home)
        return self

    def fail(self, why):
        self.log.flush()
        with open(self.logpath, errors="replace") as f:
            print(f.read()[-6000:])
        raise SystemExit(f"SETUP FAILURE {self.arm}: {why}")

    def login(self, password):
        self.token = None
        status, body = self.req("POST", "/api/auth/login", {"username": "unsloth", "password": password})
        if status != 200:
            self.fail(f"login {status}")
        self.token = body["access_token"]

    def req(self, method, path, body=None, raw=None, ctype=None, timeout=180):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        headers = {"Content-Type": ctype or "application/json"} if data is not None else {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            text = e.read()
            try:
                return e.code, json.loads(text)
            except ValueError:
                return e.code, text.decode(errors="replace")[:500]

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(30)
        self.log.close()
        time.sleep(2)

    def add(self, api, path, recursive=None, keep=False, tag="add"):
        body = {"path": path}
        if recursive is not None:
            body["recursive"] = recursive
        status, answer = self.req("POST", APIS[api], body)
        emit(tag, arm=self.arm, api=api, typed=path, recursive=recursive, status=status, body=answer)
        if status == 201 and not keep:
            self.req("DELETE", f"{APIS[api]}/{answer['id']}")
        return status, answer

    def rows(self, api="hub", tag="rows", note=""):
        status, answer = self.req("GET", APIS[api])
        emit(tag, arm=self.arm, api=api, note=note, status=status, body=answer)
        return answer.get("folders", []) if isinstance(answer, dict) else []

    def local(self, needle, note=""):
        """What On Device lists, filtered to the demo files."""
        status, answer = self.req("GET", "/api/hub/local")
        found = [{k: m.get(k) for k in ("display_name", "path", "source")}
                 for m in (answer.get("models", []) if isinstance(answer, dict) else [])
                 if needle.lower() in str(m.get("path", "")).lower()]
        emit("ondevice", arm=self.arm, note=note, status=status, needle=needle, found=found)
        return found


def matrix(studio, paths):
    for path in paths:
        for api in APIS:
            studio.add(api, path)


def repo_dirs():
    return os.environ["BASE_DIR"], os.environ["HEAD_DIR"]
