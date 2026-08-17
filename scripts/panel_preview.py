#!/usr/bin/env python3
"""Dry-run a job's prompt: ask gemma for a scene, queue no image.

The drivers spend 20-80 minutes on a full run, most of it in the image model.
Editing an instruction needs faster feedback than that, so this submits only the
CLIPLoader -> TextGenerate -> PreviewAny sub-graph the drivers already use for
scene generation.
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts import jobcfg  # noqa: E402

SERVER = "http://127.0.0.1:8188"

# Which config key holds the instruction, and what the driver formats it with.
INSTRUCTION_KEY = {
    "ideogram": "scene_instruction",
    "demotivator": "scene_instruction",
    "background": "instruction",
}

MAX_LENGTH = {"ideogram": 512, "demotivator": 512, "background": 256}


def sample_context(job_id: str) -> dict:
    """Stand-in values for the placeholders the driver supplies at runtime."""
    contexts = {
        "ideogram": {
            "quote": "The light shines in the darkness",
            "source": "John 1:5",
            "subject": "a still lake or river reflecting the sky",
        },
        "demotivator": {"subject": "a lone climber reaching a summit at dawn"},
        "background": {"subject": "a vast futuristic city at dusk seen from a high vantage point"},
    }
    return contexts.get(job_id, {})


def build_graph(job_id: str, values: dict, seed: int) -> dict:
    """The gemma-only graph for one preview. Raises ConfigError on a bad template."""
    key = INSTRUCTION_KEY.get(job_id)
    if key is None:
        raise jobcfg.ConfigError(f"{job_id} has no prompt to preview")

    schema = jobcfg.load_schema(job_id)
    merged = {**jobcfg.defaults(job_id), **values}
    # Validate the whole posted set, not just the instruction: a bad value
    # elsewhere (a non-string `gemma`, say) should surface here as a clean
    # ConfigError naming the field, not as an opaque error from ComfyUI later.
    jobcfg.validate(schema, merged)

    try:
        prompt = merged[key].format(**sample_context(job_id))
    except (KeyError, IndexError, ValueError) as e:
        raise jobcfg.ConfigError(f"{key}: template did not format ({e})") from e

    return {
        "clip": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": merged.get("gemma", "gemma4_e4b_it_fp8_scaled.safetensors"),
            "type": "ideogram4", "device": "default"}},
        "gen": {"class_type": "TextGenerate", "inputs": {
            "clip": ["clip", 0], "prompt": prompt,
            "max_length": MAX_LENGTH.get(job_id, 512),
            "sampling_mode": "on", "sampling_mode.temperature": 1.0,
            "sampling_mode.top_k": 64, "sampling_mode.top_p": 0.95,
            "sampling_mode.min_p": 0.05, "sampling_mode.repetition_penalty": 1.05,
            "sampling_mode.seed": seed, "thinking": False,
            "use_default_template": True}},
        "out": {"class_type": "PreviewAny", "inputs": {"source": ["gen", 0]}},
    }


def submit(graph: dict, timeout: int = 30) -> str:
    body = json.dumps({"prompt": graph}).encode()
    req = urllib.request.Request(f"{SERVER}/prompt", data=body,
                                 headers={"Content-Type": "application/json"})
    # urllib.error.HTTPError (a connection that succeeded but got an error
    # status) is deliberately left to propagate as-is -- it is an OSError
    # subclass, and the caller distinguishes "ComfyUI answered with an
    # error" from "ComfyUI is unreachable" by catching it ahead of OSError.
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        try:
            return json.load(resp)["prompt_id"]
        except json.JSONDecodeError as e:
            raise RuntimeError(f"ComfyUI's /prompt response was not valid JSON ({e})") from e


def fetch(pid: str, timeout: int = 30) -> dict | None:
    with urllib.request.urlopen(f"{SERVER}/history/{pid}", timeout=timeout) as fh:
        try:
            history = json.load(fh)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"ComfyUI's /history response was not valid JSON ({e})") from e
    if pid not in history:
        return None
    status = history[pid]["status"]
    if status.get("status_str") == "error":
        raise RuntimeError("ComfyUI reported an error running the preview")
    return history[pid]["outputs"] if status.get("completed") else None
