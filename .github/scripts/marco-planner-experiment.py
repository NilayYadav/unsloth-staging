import argparse
import importlib.util
import json
import os
from pathlib import Path

import httpx

SOURCE_PROBE = Path(os.environ.get("MARCO_PLATFORM_PROBE", "/private/tmp/unsloth-20582-platform-YDpqBg/marco_platform_probe.py"))
module_spec = importlib.util.spec_from_file_location("platform_probe", SOURCE_PROBE)
probe = importlib.util.module_from_spec(module_spec)
module_spec.loader.exec_module(probe)

ROOT = Path(os.environ.get("MARCO_PROBE_ROOT", Path(__file__).resolve().parent))
ENGINE = Path(os.environ.get("MARCO_LLAMA", Path.home() / ".unsloth/llama.cpp/llama-server"))
MODEL = ROOT / "Marco-DeepResearch-8B-Q4_K_M.gguf"
PLANNER_FORMAT = ROOT / "planner-format.json"
SCHEMA = {"type": "json_schema", "json_schema": {"name": "research_plan", "strict": True, "schema": {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "steps": {
            "type": "array", "minItems": 1, "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {"title": {"type": "string"}, "query": {"type": "string"}},
                "required": ["title", "query"], "additionalProperties": False,
            },
        },
    },
    "required": ["title", "steps"], "additionalProperties": False,
}}}

def summarize(result):
    print(json.dumps(result), flush=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--name", required=True)
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    state = ROOT / args.name
    state.mkdir(exist_ok=True)
    PLANNER_FORMAT.unlink(missing_ok=True)
    if os.environ.get("MARCO_PLANNER_EXPERIMENT") == "1":
        src = args.source / "studio/backend/core/research_runs.py"
        data = src.read_text()
        needle = "                        request = client.build_request("
        assert data.count(needle) == 1
        data = data.replace(needle, '                        if phase == "planning":\n                            from pathlib import Path\n                            root = Path(os.environ["MARCO_PROBE_ROOT"])\n                            (root / "planner-request.json").write_text(json.dumps(payload))\n                            override = root / "planner-format.json"\n                            if override.is_file():\n                                fmt = json.loads(override.read_text())\n                                if fmt is None:\n                                    payload.pop("response_format", None)\n                                else:\n                                    payload["response_format"] = fmt\n' + needle)
        needle = "            return report, reasoning, finish_reason, usage"
        assert data.count(needle) == 1
        src.write_text(data.replace(needle, '            if phase == "planning":\n                from pathlib import Path\n                with (Path(os.environ["MARCO_PROBE_ROOT"]) / "planner-observations.jsonl").open("a") as f:\n                    f.write(json.dumps({"format": payload.get("response_format"), "answer": report, "reasoning": reasoning, "finish": finish_reason, "usage": usage}) + "\\n")\n' + needle))
    with probe.studio(args.source, state, ENGINE, "live") as (client, pid):
        model, status = probe.load(client, MODEL, 99 if os.uname().sysname == "Darwin" else 0)
        summarize({"model": model, "status": status})
        assert Path(model.replace(chr(92), "/")).name.casefold() in (MODEL.name.casefold(), MODEL.stem.casefold()), model
        try:
            for _ in range(args.repeats):
                result = probe.research(client, model, finish=args.report)
                summarize({"ordinary": result})
                if args.report:
                    assert result.get("valid_steps"), result
                    assert "completed" in result["states"] and result.get("report_chars"), result
            if args.compare:
                for name, fmt in (("schema", SCHEMA), ("prompt_only", None)):
                    PLANNER_FORMAT.write_text(json.dumps(fmt))
                    summarize({name: probe.research(client, model)})
        finally:
            PLANNER_FORMAT.unlink(missing_ok=True)
            probe.api(client, "POST", "/api/inference/unload", {"model_path": model})

if __name__ == "__main__":
    main()
