#!/usr/bin/env python3
"""ComfyUI HTTP client for the background generator.

Follows the urllib pattern already used by scripts/binary_veritas_generate.py
rather than adding a `requests` dependency.
"""
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

SERVER = "http://127.0.0.1:8188"


def submit(graph: dict) -> str:
    body = json.dumps({"prompt": graph}).encode()
    req = urllib.request.Request(
        f"{SERVER}/prompt", data=body, headers={"Content-Type": "application/json"}
    )
    return json.load(urllib.request.urlopen(req, timeout=30))["prompt_id"]


def poll(pid: str, tries: int = 240, interval: int = 5) -> dict | None:
    """Wait for a prompt to finish. Returns its outputs, or None on failure."""
    for _ in range(tries):
        time.sleep(interval)
        h = json.load(urllib.request.urlopen(f"{SERVER}/history/{pid}", timeout=30))
        if pid not in h:
            continue
        status = h[pid]["status"]
        if status.get("completed"):
            return h[pid]["outputs"]
        if status.get("status_str") == "error":
            return None
    return None


def upload_image(path: Path, subfolder: str = "bgtiles") -> str:
    """Upload a tile and return the reference a LoadImage node expects."""
    boundary = "----bgboundary7680"
    parts = [
        f"--{boundary}\r\n".encode(),
        (
            f'Content-Disposition: form-data; name="image"; '
            f'filename="{path.name}"\r\n'
        ).encode(),
        b"Content-Type: image/png\r\n\r\n",
        path.read_bytes(),
        b"\r\n",
        f"--{boundary}\r\n".encode(),
        b'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n',
        f"--{boundary}\r\n".encode(),
        b'Content-Disposition: form-data; name="subfolder"\r\n\r\n',
        subfolder.encode(),
        b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ]
    req = urllib.request.Request(
        f"{SERVER}/upload/image",
        data=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    resp = json.load(urllib.request.urlopen(req, timeout=120))
    sub = resp.get("subfolder") or ""
    return f"{sub}/{resp['name']}" if sub else resp["name"]


def fetch_image(info: dict) -> bytes:
    query = urllib.parse.urlencode(
        {
            "filename": info["filename"],
            "subfolder": info.get("subfolder", ""),
            "type": info.get("type", "output"),
        }
    )
    return urllib.request.urlopen(f"{SERVER}/view?{query}", timeout=180).read()


def wait_for_idle(
    tries: int = 720, interval: int = 5, notify=None, notify_every: int = 24
) -> bool:
    """Block until nothing is running or pending.

    Worth doing: during probing the hourly demotivator job fired mid-run and
    blocked the queue for 19m26s, inflating a 92s job to 872s.

    `notify` is called with a progress string while waiting. Without it a busy
    queue produces total silence — an observed 22-minute wait was
    indistinguishable from a hang in the log.
    """
    for i in range(tries):
        q = json.load(urllib.request.urlopen(f"{SERVER}/queue", timeout=30))
        running = len(q.get("queue_running") or [])
        pending = len(q.get("queue_pending") or [])
        if not running and not pending:
            if notify and i:
                notify(f"queue idle after {i * interval}s wait")
            return True
        if notify and i % notify_every == 0:
            notify(
                f"waiting for queue: {running} running, {pending} pending "
                f"({i * interval}s elapsed)"
            )
        time.sleep(interval)
    return False


def run(graph: dict, node: str, tries: int = 240) -> bytes | None:
    """Submit a graph and return the bytes of the first image saved by `node`."""
    outputs = poll(submit(graph), tries=tries)
    if not outputs or node not in outputs:
        return None
    images = outputs[node].get("images") or []
    return fetch_image(images[0]) if images else None
