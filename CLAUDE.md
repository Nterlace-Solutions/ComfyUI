# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What is ComfyUI

ComfyUI is a modular, graph/node-based visual AI engine for generative workflows (image, video, audio, 3D). Users build workflows by connecting nodes in a DAG; the execution engine handles caching, scheduling, and GPU memory management. The frontend is a separate TypeScript repo (compiled artifacts live in `web/`).

## Commands

### Running
```bash
python main.py                          # Start server at http://localhost:8188
python main.py --listen 0.0.0.0 --port 8188
python main.py --cpu                    # CPU-only mode
```

### Linting (CI runs both on every push/PR)
```bash
ruff check .                            # Full repo
pylint comfy_api_nodes                  # Only comfy_api_nodes
```

### Testing
```bash
pip install -r tests-unit/requirements.txt   # One-time setup

python -m pytest tests-unit                  # All unit tests
python -m pytest tests-unit/comfy_test/ -v   # Single test directory
python -m pytest tests-unit/comfy_test/test_file.py::test_name  # Single test

python -m pytest tests/execution -v --skip-timing-checks   # Execution tests (need running server)
python -m pytest -m "not inference"          # Skip GPU inference tests
```

CI uses Python 3.12 with CPU-only PyTorch for unit tests.

## Architecture

### Entry point and server
- `main.py` -- startup sequence: parse args, init GPU, load nodes, start aiohttp server
- `server.py` -- aiohttp async web server with WebSocket for real-time updates
- `comfy/cli_args.py` -- all CLI flags (60+)

### Node system (two patterns coexist)

**Legacy pattern** (most nodes in `nodes.py` and `comfy_extras/`):
```python
class MyNode(ComfyNodeABC):
    @classmethod
    def INPUT_TYPES(s) -> InputTypeDict:
        return {"required": {"text": (IO.STRING, {"multiline": True})}}
    RETURN_TYPES = (IO.IMAGE,)
    FUNCTION = "run"
    CATEGORY = "category"

    def run(self, text):
        ...
```
Nodes declare class-level metadata (`INPUT_TYPES`, `RETURN_TYPES`, `FUNCTION`, `CATEGORY`). The execution engine calls the method named by `FUNCTION`.

**New API pattern** (`comfy_api/latest/`, `comfy_api_nodes/`):
- Nodes inherit from `ComfyNode`, use `define_schema()`, structured IO types
- Versioned API: `comfy_api/v0_0_1/`, `v0_0_2/`, `latest/`
- `comfy_api_nodes/` contains external service integrations (Stability, OpenAI, Gemini, etc.)

### Execution engine (`comfy_execution/`)
- `graph.py` -- DAG representation, `DynamicPrompt` for runtime graph expansion
- `caching.py` -- multiple strategies: `LRUCache`, `RAMPressureCache`, `HierarchicalCache`
- `graph_utils.py` -- `ExecutionBlocker` for conditional execution
- Only changed nodes and their dependents re-execute (smart caching)

### Core library (`comfy/`)
- `model_management.py` -- GPU detection (NVIDIA/AMD/Intel/Apple), VRAM allocation, model offloading
- `samplers.py`, `sample.py` -- diffusion sampling
- `sd.py` -- Stable Diffusion model loading (CLIP, VAE, checkpoints)
- `model_patcher.py` -- runtime model modification (LoRA, etc.)
- `comfy_types/` -- shared type definitions including `IO` enum and `ComfyNodeABC`

### Custom nodes
- Placed in `custom_nodes/` directory
- Loaded dynamically via `importlib` during startup
- Must export `NODE_CLASS_MAPPINGS` dict
- Controlled with `--disable-all-custom-nodes` or `--whitelist-custom-nodes`

### Other key directories
- `comfy_extras/` -- built-in extra nodes (audio, video, sampling, compositing)
- `app/` -- application layer: logging, SQLAlchemy database with Alembic migrations, asset management
- `folder_paths.py` -- model directory resolution; `extra_model_paths.yaml` for custom paths
- `blueprints/` -- pre-configured workflow templates (JSON)

## Linting rules

Ruff selects: `N805`, `S307`, `S102`, `E`, `T` (print usage), `W`, `F` (Pyflakes). Ignores `E501` (line length), `E722` (bare except), `E731`, `E712`, `E402`, `E741`. Pylint is lenient -- disables docstring, naming, and complexity checks. See `pyproject.toml` for full config.

## Key types

`IO` enum in `comfy/comfy_types/` defines all node I/O types: `STRING`, `INT`, `FLOAT`, `IMAGE`, `LATENT`, `MODEL`, `CLIP`, `VAE`, `CONDITIONING`, etc. These are the connectors between nodes in the graph.
