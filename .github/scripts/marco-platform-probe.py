import argparse
import contextlib
import json
import os
import platform
import re
import secrets
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx

BASE = "e6903c7563a66f117e567be095ab6eb53fc5fcbc"
HEAD = "785c8d4d495887b76dab4ade612d535682d479eb"
LEAK = "I should return only the requested word."
REPLAY = (
    "<think>\nThe user wants an exact reply.\n</think>\n\nOK\n</think>\n\n"
    + LEAK + "\n</think>\n\nOK"
)
PLAN = "Summarise the invention and spread of the printing press in 15th-century Europe."
JSON_PROMPT = (
    "Output only a JSON array of two web search query strings about the invention "
    "of the printing press. No prose."
)


def git(source, *args):
    return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()


def api(client, method, route, body=None):
    response = client.request(method, route, json=body)
    if response.is_error:
        raise RuntimeError(f"{method} {route} {response.status_code}: {response.text[:1200]}")
    return response.json()


@contextlib.contextmanager
def studio(source, state, llama, side):
    home = state / side
    home.mkdir(parents=True, exist_ok=True)
    backend = source / "studio" / "backend"
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    env = {
        **os.environ, "UNSLOTH_HOME": str(home), "UNSLOTH_STUDIO_HOME": str(home / "studio"),
        "UNSLOTH_LLAMA_CPP_PATH": str(llama.parent), "LLAMA_SERVER_PATH": str(llama),
        "PYTHONPATH": os.pathsep.join(map(str, [backend, source])),
        "HF_HOME": str(state / "hf-cache"), "HF_HUB_OFFLINE": "1",
        "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1", "NO_PROXY": "127.0.0.1,localhost",
    }
    with (state / f"{side}-studio.log").open("w", encoding="utf-8") as log:
        kwargs = {"start_new_session": True} if os.name != "nt" else {}
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=backend, env=env, stdout=log, stderr=log, **kwargs,
        )
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=360, trust_env=False) as client:
                for _ in range(300):
                    try:
                        if client.get("/api/auth/status", timeout=0.5).is_success:
                            break
                    except httpx.TransportError:
                        pass
                    if proc.poll() is not None:
                        raise RuntimeError(f"{side} backend stopped during startup")
                    time.sleep(0.2)
                else:
                    raise RuntimeError(f"{side} backend never reached its auth endpoint")
                boot = home / "studio" / "auth" / ".bootstrap_password"
                saved = home / "test-password"
                if not saved.exists():
                    saved.touch(mode=0o600)
                    saved.write_text("Studio-Platform-Test-" + secrets.token_hex(22))
                password = saved.read_text()
                bootstrap = boot.read_text().strip() if boot.exists() else None
                auth = api(client, "POST", "/api/auth/login", {
                    "username":"unsloth", "password":bootstrap or password,
                })
                client.headers["Authorization"] = "Bearer " + auth["access_token"]
                if bootstrap:
                    auth = api(client, "POST", "/api/auth/change-password", {
                        "current_password":bootstrap, "new_password":password,
                    })
                    client.headers["Authorization"] = "Bearer " + auth["access_token"]
                key = api(client, "POST", "/api/auth/api-keys", {"name":"platform-e2e","expires_in_days":1})
                client.headers["Authorization"] = "Bearer " + key["key"]
                yield client, proc.pid
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def load(client, model, gpu_layers, grammar=None, threads=0):
    flags = []
    if threads:
        flags.extend(["--threads", str(threads), "--threads-batch", str(threads)])
    if grammar:
        flags.extend(["--grammar-file", str(grammar)])
    args = {"llama_extra_args": flags}
    if gpu_layers >= 0:
        args.update(gpu_layers=gpu_layers, gpu_memory_mode="manual")
    api(client, "POST", "/api/inference/load", {
        "model_path": str(model), "max_seq_length": 8192, **args,
    })
    status = api(client, "GET", "/api/inference/status")
    assert status.get("is_gguf") and status.get("active_model") and status.get("supports_reasoning"), {
        key:status.get(key) for key in ("active_model","is_gguf","supports_reasoning")
    }
    return status["active_model"], {
        key:status[key] for key in ("active_model","is_gguf","supports_reasoning","engine","gpu_layers",
                                    "effective_gpu_layers","inference_device","placement") if key in status
    }


def decode(client, model, stream, prompt, max_tokens, seed, temperature):
    body = {"model":model, "messages":[{"role":"user","content":prompt}],
            "stream":stream, "enable_thinking":True, "enable_tools":False, "tool_choice":"none",
            "seed":seed, "temperature":temperature, "max_tokens":max_tokens}
    if not stream:
        choice = api(client, "POST", "/v1/chat/completions", body)["choices"][0]
        message = choice["message"]
        return message.get("content") or "", message.get("reasoning_content") or "", choice["finish_reason"]
    answer, reasoning, finish = [], [], None
    done = False
    with client.stream("POST", "/v1/chat/completions", json=body) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                done = True
                break
            part = json.loads(data)
            if part.get("error"):
                raise RuntimeError(str(part["error"])[:1200])
            for choice in part.get("choices") or []:
                finish = choice.get("finish_reason") or finish
                delta = choice.get("delta") or {}
                answer.append(delta.get("content") or "")
                reasoning.append(delta.get("reasoning_content") or "")
    assert done, "Stream ended without [DONE]"
    return "".join(answer), "".join(reasoning), finish


def research(client, model, finish=False):
    suffix = uuid.uuid4().hex
    tid, mid = f"e2e-{suffix}", f"msg-{suffix}"
    now = time.time_ns() // 1_000_000
    api(client, "POST", "/api/chat/threads", {
        "id":tid,"title":"Marco platform check","modelType":"base","modelId":model,"createdAt":now,
    })
    api(client, "PUT", f"/api/chat/threads/{tid}/messages/{mid}", {
        "id":mid,"threadId":tid,"role":"user","content":[{"type":"text","text":PLAN}],"createdAt":now,
    })
    run = api(client, "POST", "/api/chat/research-runs", {
        "threadId":tid,"userMessageId":mid,"inferenceRequest":{"model":model},
        "budgets":{"maxSteps":3,"maxSources":6} if finish else {"maxSteps":30,"maxSources":60},
        "websitePolicy":{"allowedDomains":[],"blockedDomains":[]},
    })
    path = "/api/chat/research-runs/" + run["id"]
    states = []
    approved = False
    plan_result = {}
    try:
        deadline = time.monotonic() + (1050 if finish else 400)
        while time.monotonic() < deadline:
            run = api(client, "GET", path)
            if not states or states[-1] != run["status"]:
                states.append(run["status"])
                if finish:
                    print("FULL_RESEARCH_PHASE", run["status"], flush=True)
            steps = (run.get("plan") or {}).get("steps") or []
            if steps:
                plan_result = {"steps":len(steps),
                               "valid_steps":all(isinstance(step,dict) and step.get("title") and step.get("query") for step in steps)}
                if not finish:
                    return {"states":states, **plan_result, "error":run.get("error")}
            if finish and not approved and run["status"] == "awaiting_approval":
                assert plan_result.get("valid_steps"), run.get("plan")
                api(client, "POST", path + "/approve", {
                    "planRevision":run["planRevision"], "planHash":run["planHash"],
                })
                approved = True
            if run["status"] in ("failed","cancelled","completed"):
                report = run.get("report") or ""
                return {"states":states, "steps":0, **plan_result, "error":run.get("error"),
                        "report_chars":len(report), "source_count":len(run.get("sources") or []),
                        "inline_citations":len(re.findall(r"\]\(https?://", report)),
                        "markdown_heading":report.startswith("# "),
                        "answers_repro_question":"gutenberg" in report.lower() and "printing press" in report.lower()}
            time.sleep(0.5)
        return {"states":states, "steps":0, **plan_result, "error":"Timed out waiting for research"}
    finally:
        if run["status"] not in ("failed","cancelled","completed"):
            api(client, "POST", path + "/cancel")


def cuda_allocations(studio_pid):
    descendants = {studio_pid}
    ps = subprocess.check_output(["ps", "-eo", "pid=,ppid="], text=True)
    pairs = [tuple(map(int, line.split())) for line in ps.splitlines() if line.strip()]
    while True:
        updated = descendants | {pid for pid, parent in pairs if parent in descendants}
        if updated == descendants:
            break
        descendants = updated
    apps = subprocess.check_output(
        ["nvidia-smi","--query-compute-apps=pid,used_gpu_memory","--format=csv,noheader,nounits"],
        text=True,
    )
    return [int(m.group(2)) for line in apps.splitlines()
            if (m := re.fullmatch(r"\s*(\d+),\s*(\d+)\s*",line)) and int(m.group(1)) in descendants]


def main():
    cli = argparse.ArgumentParser()
    for arg in ("before","after","state","model","llama"):
        cli.add_argument("--"+arg, required=True, type=Path)
    cli.add_argument("--platform", required=True, choices=("windows","wsl2","cuda"))
    cli.add_argument("--gpu-layers", type=int, default=0)
    cli.add_argument("--natural", type=int, default=1)
    cli.add_argument("--finish-research", action="store_true")
    cli.add_argument("--side", choices=("before","after","both"), default="both")
    cli.add_argument("--threads", type=int, default=0)
    cli.add_argument("--natural-max-tokens", type=int, default=1500)
    cli.add_argument("--skip-replay", action="store_true")
    args = cli.parse_args()
    args.state.mkdir(parents=True, exist_ok=True)
    kernel = platform.release()
    if args.platform == "wsl2":
        assert "wsl2" in kernel.lower(), f"Actual WSL2 kernel required, got {kernel}"
    if args.platform == "windows":
        assert os.name == "nt", platform.system()
    if args.platform == "cuda":
        assert args.gpu_layers > 0, "At least one layer must be offloaded for CUDA coverage"
        gpu = subprocess.check_output(
            ["nvidia-smi","--query-gpu=name,driver_version,memory.free","--format=csv,noheader"],
            text=True,
        ).strip()
    else:
        gpu = None
    grammar = args.state / "marco-replay.gbnf"
    grammar.write_text(f"root ::= {json.dumps(REPLAY)}\n", encoding="utf-8")
    report = {"platform":args.platform,"os":platform.system(),"kernel":kernel,"gpu":gpu,
              "requested_gpu_layers":args.gpu_layers,"model":args.model.name,"results":{}}
    print("PLATFORM", json.dumps({k:v for k,v in report.items() if k != "results"}), flush=True)
    for side, source, ref in (("before", args.before, BASE), ("after", args.after, HEAD)):
        if args.side not in ("both",side):
            continue
        actual = git(source,"rev-parse","HEAD")
        if side == "after" and actual != ref:
            # The Windows harness sits in a separate disposable commit. Its source files must match the candidate.
            assert not git(source,"diff","--name-only",ref,"HEAD","--","studio","unsloth","unsloth_cli"), actual
        else:
            assert actual == ref, (side, actual)
        print("SIDE", side, ref, flush=True)
        replay = []
        cuda_memory = {}
        full_research = None
        status = {}
        if not args.skip_replay:
            with studio(source, args.state, args.llama, side + "-replay") as (client, studio_pid):
                model, status = load(client, args.model, args.gpu_layers, grammar, args.threads)
                if args.platform == "cuda":
                    cuda_memory["replay"] = cuda_allocations(studio_pid)
                    print("CUDA_STUDIO_DEVICE_MIB", side, json.dumps(cuda_memory["replay"]), flush=True)
                    assert any(size > 0 for size in cuda_memory["replay"]), "Studio subprocess has no observable CUDA allocation"
                try:
                    for stream in (False, True):
                        text, thought, finish = decode(client, model, stream, "Reply with exactly: OK", 180, 42, 0.0)
                        facts = {"stream":stream,"closing_tags":text.count("</think>"),"content":text,
                                 "extra_reasoning_in_trace":LEAK in thought,"finish":finish}
                        print("REPLAY", side, json.dumps(facts), flush=True)
                        assert finish == "stop", facts
                        assert facts["closing_tags"] == (2 if side == "before" else 0), facts
                        assert facts["extra_reasoning_in_trace"] == (side == "after"), facts
                        if side == "after":
                            assert text == "OK", facts
                        else:
                            assert LEAK in text, facts
                        replay.append(facts)
                finally:
                    api(client,"POST","/api/inference/unload",{"model_path":model})
        with studio(source, args.state, args.llama, side + "-natural") as (client, studio_pid):
            model, natural_status = load(client,args.model,args.gpu_layers,threads=args.threads)
            if not status:
                status = natural_status
            log = args.state / f"{side}-natural-studio.log"
            launch_lines = [line for line in log.read_text(encoding="utf-8",errors="replace").splitlines()
                            if "Starting llama-server:" in line]
            assert launch_lines and not any("--grammar" in line for line in launch_lines), "Natural model launch has a grammar override"
            print("NATURAL_WITHOUT_REPLAY_GRAMMAR", side, flush=True)
            if args.platform == "cuda":
                cuda_memory["natural"] = cuda_allocations(studio_pid)
                print("CUDA_STUDIO_NATURAL_DEVICE_MIB", side, json.dumps(cuda_memory["natural"]), flush=True)
                assert any(size > 0 for size in cuda_memory["natural"]), "Natural Studio process has no observable CUDA allocation"
            natural = []
            try:
                for index in range(args.natural):
                    for stream, prompt in ((False,"Reply with exactly: OK"),(True,JSON_PROMPT)):
                        answer, thought, finish = decode(client,model,stream,prompt,args.natural_max_tokens,index+7,0.6)
                        valid_json = None
                        if stream:
                            try:
                                parsed = json.loads(answer)
                                valid_json = isinstance(parsed,list) and len(parsed)==2 and all(isinstance(val,str) for val in parsed)
                            except ValueError:
                                valid_json = False
                        facts = {"stream":stream,"seed":index+7,"finish":finish,
                                 "closing_tags":answer.count("</think>"),"answer_length":len(answer),
                                 "reasoning_length":len(thought),"valid_json_array":valid_json,
                                 "answer_tail":answer[-280:]}
                        print("NATURAL", side, json.dumps(facts), flush=True)
                        natural.append(facts)
                research_result = research(client, model)
                print("RESEARCH", side, json.dumps(research_result), flush=True)
                if side == "after" and args.finish_research and research_result.get("valid_steps"):
                    print("BEGIN_FULL_RESEARCH", side, flush=True)
                    full_research = research(client, model, finish=True)
                    print("FULL_RESEARCH", side, json.dumps(full_research), flush=True)
            finally:
                api(client,"POST","/api/inference/unload",{"model_path":model})
        report["results"][side] = {"status":status,"replay":replay,"natural":natural,"research":research_result,
                                    "cuda_memory_mib":cuda_memory,"full_research":full_research}
        (args.state / "results.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    if args.platform == "cuda":
        for side in report["results"]:
            logs = [
                *args.state.glob(f"{side}-*-studio.log"),
                *(args.state / f"{side}-natural" / "studio/logs").rglob("*.log"),
                *(args.state / f"{side}-replay" / "studio/logs").rglob("*.log"),
            ]
            snippets = []
            for path in logs:
                if path.is_file():
                    snippets.extend(line.strip() for line in path.read_text(encoding="utf-8",errors="replace").splitlines()
                                    if re.search(r"offloaded [1-9]\d*\s*(?:/|of)\s*\d+ layers to GPU|CUDA\d+ model buffer size",line,re.I))
            print("CUDA_OFFLOAD", side, json.dumps(snippets[:5]), flush=True)
    if not args.skip_replay:
        print("PASS repeated-tag checks",args.platform,args.side,flush=True)
    if "after" not in report["results"]:
        return
    result = report["results"]["after"]["research"]
    if not result["steps"] or not result["valid_steps"]:
        raise SystemExit("The patched Deep Research run did not produce a valid plan")
    if args.finish_research:
        full = report["results"]["after"]["full_research"] or {}
        if not (
            full.get("report_chars", 0) >= 400 and full.get("source_count", 0) > 0
            and full.get("markdown_heading") and full.get("answers_repro_question")
            and "completed" in full.get("states", [])
        ):
            raise SystemExit("The approved Deep Research run did not produce a completed report")


if __name__ == "__main__":
    main()
