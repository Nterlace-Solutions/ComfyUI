# PRD: Ideogram 4 Structured-Prompt Workflow for ComfyUI (Local, Mac Mini 64 GB / MPS)

## 1. Overview & Context

This document specifies a **local-first** Ideogram 4 image-generation workflow for ComfyUI **v0.24.1**.

The goal is a structured, JSON-driven prompting front end that compiles down to the **real, open-weight Ideogram 4 diffusion model that now ships in ComfyUI v0.24.1** and runs entirely on the deployment target:

- **Hardware:** Mac Mini, Apple Silicon, **64 GB unified memory**.
- **Backend:** PyTorch **MPS** (`torch.backends.mps.is_available()` is True), torch 2.11.0. (torch is fixed; do not change it.)
- **Primary path:** local model on the Mac Mini (no internet, no credits).
- **Secondary/alternative path:** the cloud `IdeogramV4` API node (needs internet + paid Comfy/Ideogram credits).

The structured-prompt layer (JSON, regions, bounding boxes) is a **prompt-engineering front end**. It is implemented as new custom nodes that produce text/conditioning the existing ComfyUI nodes already accept. See §4 for exactly where the JSON is and is not consumed natively.

---

## 2. Reality vs. Original Draft (what was corrected)

The original PRD was written against an imagined version of ComfyUI. Corrections, all verified against source in this repo:

| Claim in original draft | Reality in v0.24.1 |
| --- | --- |
| "Ideogram 4 is a 9.3B open-weight model trained from scratch." | A **local Ideogram 4 model genuinely exists** in this codebase (`comfy/ldm/ideogram4/model.py`). The architecture is verifiable; **the parameter count is not stated in code** — treat "≈9B" as *per upstream model card (verify)*, not asserted here. |
| "Available as `ideogram-4-fp8` for VRAM efficiency." | **No fp8 weights or fp8 code path are special-cased for Ideogram 4.** The model declares `supported_inference_dtypes = [torch.bfloat16, torch.float32]`. The generic `UNETLoader` exposes `fp8_e4m3fn / fp8_e5m2` weight-dtype options that *can* be applied to any diffusion model, but **fp8 matmul is not accelerated on MPS** and is not the intended path here. Run **bf16** on the Mac Mini. See §3.5. |
| "The model expects tokenized structured maps / native JSON layout." | The **local** model does **not** consume the [ymin,xmin,ymax,xmax] JSON schema. It consumes Qwen3-VL hidden-state features from plain text (§3.2). The structured JSON is a **front-end convention** we flatten into a prompt string. **Only the cloud V4 API** has a literal `json_prompt` field (`comfy_api_nodes/apis/ideogram.py`), and even that is **not exposed** by the current `IdeogramV4` node (it only sends `text_prompt`). |
| "Structured prompts circumvent the safety filter." | The local model has **no server-side safety filter / gray-canvas behavior** — that is a hosted-API phenomenon. Reframed as a **usability rationale**: structured/region prompts give more reliable layout/typography. Not presented as a "bypass." |
| "Local Gemma 4 LLM parser." | **"Gemma 4" does not exist.** Use a real local model (e.g. Gemma 2 / Gemma 3, Qwen, Llama) via a local runner (Ollama or MLX). Marked as the implementer's choice. |
| "License: non-commercial open-weight." | **Not encoded in this repo.** Stated as *per upstream model card (verify)*. |

---

## 3. Technical Foundation — How Local Ideogram 4 Loads & Runs in v0.24.1

All facts below are read directly from the repo.

### 3.1 Model architecture (`comfy/ldm/ideogram4/model.py`)
- `Ideogram4Transformer2DModel`: a **single-stream NextDiT / Lumina2-family DiT**.
- Packs one sequence of `[text tokens, image tokens]` with **block-diagonal segment attention** and **3D interleaved MRoPE**.
- Config (from `supported_models.Ideogram4` / `model_detection`):
  - `num_layers = 34`, `num_attention_heads = 18`, `attention_head_dim = 256` → `emb_dim = 4608`.
  - `intermediate_size = 12288`, `adaln_dim = 512`, `norm_eps = 1e-5`.
  - `in_channels = 128` (a token = a 2×2 patch × 32 AE channels).
  - `llm_features_dim = 53248`, `rope_theta = 5_000_000`, `mrope_section = (24, 20, 20)`.
- Model type is **FLOW** (`model_base.Ideogram4`); `extra_conds` forwards `c_crossattn` and an optional `attention_mask`.
- Detection key: presence of `embed_image_indicator.weight` in the diffusion-model state dict (`model_detection.py:818`).

### 3.2 Text encoder / conditioning interface (`comfy/text_encoders/ideogram4.py`)
- Encoder is **Qwen3-VL-8B** (`Qwen3_8B` LLM, `rope_theta = 5e6`, `final_norm=False`, `lm_head=False`).
- Ideogram 4 reads a **13-layer tap** (comfy layer indices `[1,4,7,…,34,36]`) and concatenates the hidden states → **4096 × 13 = 53248-dim** feature per token (matches `llm_features_dim`).
- Tokenizer: Qwen2 tokenizer wrapped as `Qwen3VLTokenizer`; prompt is wrapped in a chat template:
  `"<|im_start|>user\n{}<|im_end|>\n<|im_start|>assistant\n"`. **Text weights are disabled** (`disable_weights=True`) — prompt-weight syntax like `(word:1.2)` has no effect.
- **Implication for the structured layer:** conditioning is produced from a **plain text string**. Our JSON/region builder must **serialize to a single descriptive prompt string** (see §4 / F-JSON-Schema). The model is not handed coordinate arrays.

### 3.3 Loaders involved (no bundled all-in-one checkpoint loader)
A local Ideogram 4 run is assembled from **three standard loaders** plus the scheduler:
1. **Diffusion model:** `UNETLoader` (`nodes.py:943`, "Load Diffusion Model") → put the Ideogram 4 DiT weights under `models/diffusion_models/`. Use `weight_dtype = default` (→ bf16) on MPS.
   - Alternatively, if a combined checkpoint exists, `CheckpointLoaderSimple` works because `supported_models.Ideogram4` is registered (`supported_models.py:2275`) and auto-detected.
2. **Text encoder:** `CLIPLoader` (`nodes.py:968`) with **`type = "ideogram4"`** → put the Qwen3-VL-8B encoder under `models/text_encoders/`. (`CLIPType.IDEOGRAM4`, `sd.py:1601`. The encoder is detected as the `QWEN3_8B` TE model and routed to the Ideogram4 tokenizer.)
3. **VAE:** `VAELoader` → an **autoencoder using the Flux2 latent format** (`latent_format = latent_formats.Flux2`): **128 latent channels, 16× spatial downscale, 32 AE channels**. Use the Flux2-family VAE file under `models/vae/`.

> There is **no** dedicated "IdeogramCheckpointLoader" / "IdeogramLoader" node. Reuse the generic loaders above.

### 3.4 Sampling / scheduler wiring
- New node **`Ideogram4Scheduler`** (`comfy_extras/nodes_ideogram4.py`, display "Ideogram 4 Scheduler", category `sampling/custom_sampling/schedulers`):
  - Inputs: `steps` (default 20), `width` (1024), `height` (1024), `mu` (0.0), `std` (1.75).
  - Output: `SIGMAS`. Builds a **resolution-aware logit-normal flow-matching schedule**; `mu` + a `log((w·h)/(512²))` term shift the logSNR, `std` is the spread.
- This is a **`SamplerCustom` / `SamplerCustomAdvanced`** flow: `Ideogram4Scheduler → SIGMAS`, a `KSamplerSelect` (e.g. `euler`) → `SAMPLER`, plus positive/negative conditioning, a latent, and the model. (Plain `KSampler` does not take the custom `SIGMAS`; prefer `SamplerCustom`.)
- `sampling_settings = {multiplier: 1.0, shift: 1.0}` and FLOW model type are already set in `supported_models.Ideogram4`.

### 3.5 Memory budget on 64 GB MPS (estimate)
- Approximate weights at **bf16 (2 bytes/param)**:
  - DiT backbone: low-tens of GB (≈9B class → ~18 GB at bf16 *if* the upstream count holds — verify).
  - Qwen3-VL-8B text encoder: **~16 GB** at bf16 (8B params).
  - VAE: ~hundreds of MB.
- `memory_usage_factor = 11.6` for `Ideogram4` (high vs peers; ComfyUI uses it to budget activation memory).
- **Verdict for 64 GB unified memory:** bf16 is the right target and should fit with ComfyUI's offloading. The text encoder is heavy — encode the prompt, then let it offload before the diffusion pass (ComfyUI's model management handles this on MPS). **fp8 is not recommended** (no MPS acceleration, no Ideogram-specific path). Keep generation resolution modest first (e.g. 1024×1024) and scale up once stable.

---

## 4. Where the JSON Lives (front-end vs. model)

- **Local model:** consumes a **plain text prompt** → Qwen3-VL features. The `[ymin,xmin,ymax,xmax]` 0–1000 schema is **NOT** consumed natively. Our nodes **compile the JSON into a descriptive English prompt** (e.g. "…a bright purple neon sign reading 'OPEN' in the upper-left region…"). Regional *conditioning* (if desired) is layered with existing `ConditioningSetArea*` nodes — see F-PathA.
- **Cloud `IdeogramV4` API node** (`comfy_api_nodes/nodes_ideogram.py`): currently exposes only `text_prompt`, but the underlying `IdeogramV4Request` schema **does** support a literal `json_prompt` dict (`apis/ideogram.py:295`). Native JSON prompting is therefore **only theoretically available on the cloud path**, and would require extending that node. This is an **optional stretch goal**, not the primary product.

**Conclusion:** the JSON schema is a **front-end / prompt-engineering convention** that compiles down to a string for the local model. Every feature below treats it that way.

### Canonical JSON schema (front-end convention)
```json
{
  "high_level_description": "string — master scene context, lens/medium, overall mood",
  "style_description": {
    "aesthetics": "string",
    "lighting": "string",
    "medium": "string"
  },
  "compositional_deconstruction": {
    "background": "string",
    "color_palette": ["#RRGGBB", "..."]
  },
  "elements": [
    {
      "type": "obj",
      "bbox": [ymin, xmin, ymax, xmax],
      "desc": "string"
    },
    {
      "type": "text",
      "bbox": [ymin, xmin, ymax, xmax],
      "desc": "string — material/style, e.g. 'a bright purple neon sign'",
      "text_to_render": "string — exact characters to print"
    }
  ]
}
```

**BBOX CONVENTION — the #1 integration error, call it out everywhere:**
- Order is **`[ymin, xmin, ymax, xmax]`** (row-first, NOT `[x, y, w, h]`).
- Values are **integers `0–1000`** (NOT 0–1 normalized, NOT raw pixels).
- The validator must **clamp** to `[0, 1000]` and ensure `ymin < ymax`, `xmin < xmax`.
- The validator must **auto-detect 0–1 floats** (all coords ≤ 1.0 and any non-integer) and rescale ×1000.

---

## 5. Features

Stable IDs. Each feature: description → user stories → per-story tests → a feature-level acceptance test. "Pure logic" tests are **pytest** under `tests-unit/` matching the repo style (plain functions/classes, no docstring requirement, `pytest.raises(...)` for errors — see `tests-unit/comfy_extras_test/nodes_number_convert_test.py`). UI/visual/full-generation behaviors get a **manual acceptance checklist** run in the ComfyUI UI on the Mac Mini.

> **Build/reuse legend:** **REUSE** = existing ComfyUI node; **BUILD** = new custom node required.

---

### F1 — F-Local-Model-Backend (load + sample local Ideogram 4 on MPS)

**Description.** Load the local Ideogram 4 DiT, Qwen3-VL-8B text encoder, and Flux2-format VAE, and produce an image with the `Ideogram4Scheduler` + `SamplerCustom` flow on Apple MPS in bf16. This is the single generation backend all three prompt paths feed.

**Reuse vs build.** REUSE: `UNETLoader`, `CLIPLoader (type=ideogram4)`, `VAELoader`, `CLIPTextEncode`, `Ideogram4Scheduler`, `KSamplerSelect`, `SamplerCustom`, `EmptyLatentImage`/`EmptySD3LatentImage`, `VAEDecode`, `SaveImage`. BUILD: none.

**User stories**
1. As a Mac Mini user, I want to load the Ideogram 4 DiT, text encoder, and VAE with stock loaders, so that I don't need a custom checkpoint node.
2. As a user, I want the `Ideogram4Scheduler` to emit sigmas matched to my width/height, so that the flow schedule is resolution-correct.
3. As a user, I want generation to run in bf16 on MPS within 64 GB, so that it completes without OOM.
4. As a user, I want a plain text prompt to produce a coherent image, so that I have a baseline before adding structured prompting.

**Tests**
- Story 1 — *Manual checklist:* Given the three files are in `models/{diffusion_models,text_encoders,vae}`, When I add `UNETLoader`, `CLIPLoader(type=ideogram4)`, `VAELoader`, Then each loads without error and the `ideogram4` type is present in `CLIPLoader`'s dropdown.
- Story 2 — *pytest* (`tests-unit/comfy_extras_test/nodes_ideogram4_test.py`):
  ```python
  import torch
  from comfy_extras.nodes_ideogram4 import ideogram4_sigmas

  def test_sigmas_length_is_steps_plus_one():
      s = ideogram4_sigmas(20, 1024, 1024, 0.0, 1.75)
      assert s.shape[0] == 21

  def test_sigmas_descending_and_end_zero():
      s = ideogram4_sigmas(12, 1024, 1024, 0.0, 1.75)
      assert torch.all(s[:-1] >= s[1:])      # monotonically non-increasing
      assert float(s[-1]) == 0.0             # forced full denoise

  def test_sigmas_resolution_shifts_schedule():
      lo = ideogram4_sigmas(20, 512, 512, 0.0, 1.75)
      hi = ideogram4_sigmas(20, 2048, 2048, 0.0, 1.75)
      assert not torch.allclose(lo, hi)      # area term changes the schedule

  def test_sigmas_dtype_float32():
      assert ideogram4_sigmas(8, 1024, 1024, 0.0, 1.75).dtype == torch.float32
  ```
- Story 3 — *Manual checklist:* Given bf16 weights, When I run a 1024×1024 / 20-step generation, Then it finishes and Activity Monitor stays under ~64 GB (text encoder offloads before the diffusion pass).
- Story 4 — *Manual checklist:* Given the plain prompt "a red apple on a wooden table", When I run the graph, Then a recognizable image is decoded.

**F1 feature-level acceptance test (E2E, manual):** A saved workflow JSON loads on the Mac Mini, runs end-to-end (loaders → `CLIPTextEncode` → scheduler → `SamplerCustom` → `VAEDecode` → `SaveImage`) for a plain prompt, and writes a non-blank PNG in one pass without OOM.

---

### F2 — F-PathA-Region-Builder (visual bounding-box prompt canvas)

**Description.** A custom node with a **click-drag canvas** where the user draws bounding boxes; each region has a **type selector (Object vs Text)**. Object regions take a `desc`. Text regions take `text_to_render` **and** `desc` (material/style). Plus global fields: high-level scene overview, a **style toggle (Photo / Art / None)**, aesthetics, lighting, medium, and a background description. The node **emits the canonical JSON** (§4) and a **compiled prompt string**. Because the local model does not ingest coordinates, regional emphasis can optionally be realized with `ConditioningSetAreaPercentage` per region.

**Reuse vs build.** BUILD: the canvas widget node ("Ideogram4 Region Builder"). The drag-canvas widget has no stock equivalent; community canvas widgets exist in **ComfyUI-KJNodes** and **ComfyUI-Impact-Pack** and may be referenced for the front-end widget. REUSE for optional regional conditioning: `ConditioningSetArea`, `ConditioningSetAreaPercentage`, `ConditioningSetMask`, `ConditioningCombine` (all in `nodes.py`).

**User stories**
1. As an artist, I want to drag boxes on a canvas and tag each Object or Text, so that I can lay out a scene visually.
2. As a designer, I want a Text region to take both the exact string and a material description, so that the rendered sign reads correctly and looks right.
3. As a user, I want global Photo/Art/None + aesthetics/lighting/medium/background fields, so that I control the overall look in one place.
4. As an integrator, I want the node to output **both** the JSON and a compiled prompt string, so that downstream nodes/the model get what they each need.
5. As a power user, I want each region optionally exported as an area-conditioning, so that I can bias placement via `ConditioningSetAreaPercentage`.

**Tests** (the JSON-emission logic is pure and unit-testable; the canvas interaction is manual)
- Story 1 & 3 — *Manual checklist:* Given the node on the graph, When I drag two boxes and set fields, Then the JSON preview shows two `elements` and the global fields populated.
- Story 2/4 — *pytest* on the pure builder function the node calls (`tests-unit/comfy_extras_test/ideogram4_region_builder_test.py`):
  ```python
  from <module> import build_region_json, compile_prompt  # the node's pure helpers

  def test_text_region_has_both_text_and_desc():
      j = build_region_json(regions=[{"type": "text", "bbox": [100,100,300,400],
                                      "text_to_render": "OPEN", "desc": "purple neon sign"}])
      el = j["elements"][0]
      assert el["type"] == "text" and el["text_to_render"] == "OPEN" and el["desc"]

  def test_object_region_has_no_text_field():
      j = build_region_json(regions=[{"type": "obj", "bbox": [0,0,500,500], "desc": "an apple"}])
      assert "text_to_render" not in j["elements"][0]

  def test_compiled_prompt_mentions_rendered_text():
      j = build_region_json(regions=[{"type": "text", "bbox": [0,0,200,200],
                                      "text_to_render": "SALE", "desc": "red banner"}])
      assert "SALE" in compile_prompt(j)
  ```
- Story 5 — *pytest:* a bbox `[ymin,xmin,ymax,xmax]` (0–1000) maps to the right `ConditioningSetAreaPercentage` fractions (x=xmin/1000, y=ymin/1000, w=(xmax-xmin)/1000, h=(ymax-ymin)/1000).
  ```python
  def test_bbox_to_area_percentage():
      x, y, w, h = bbox_to_area_pct([100, 250, 600, 750])  # y first!
      assert (x, y, w, h) == (0.25, 0.10, 0.50, 0.50)
  ```

**F2 feature-level acceptance test (E2E, manual):** Draw 1 Object + 1 Text region, fill globals (Art / neon / night / photograph / city street), run through F1; the output image shows the layout intent and renders the exact `text_to_render` string legibly.

---

### F3 — F-PathB-Local-LLM-Parser (natural language → structured JSON, offline)

**Description.** A local LLM converts a raw natural-language sentence into the canonical JSON automatically. Uses a **real local model** (e.g. Gemma 2/3, Qwen, Llama) via **Ollama or MLX** — implementer's choice (**"Gemma 4" does not exist**). Output is fed to the same validator/compiler as Paths A and C.

**Reuse vs build.** REUSE: **ComfyUI-Ollama** community nodes can drive a local Ollama model (no internet). BUILD (optional): a thin wrapper node that injects the JSON-schema system prompt and post-validates, **or** reuse the F5 validator downstream of an Ollama text node.

**User stories**
1. As a casual user, I want to type one sentence and get valid layout JSON, so that I don't hand-author coordinates.
2. As an offline user, I want the LLM to run locally (Ollama/MLX), so that no data leaves the Mac Mini.
3. As an integrator, I want the LLM output passed through the F5 validator, so that a malformed LLM response is repaired or rejected, not silently rendered.

**Tests**
- Story 1 — *pytest* on the **prompt-assembly + parsing** logic (deterministic; mock the LLM call):
  ```python
  def test_system_prompt_states_bbox_convention():
      sp = build_llm_system_prompt()
      assert "ymin, xmin, ymax, xmax" in sp and "0" in sp and "1000" in sp

  def test_parse_llm_json_block_extracts_object():
      raw = 'sure!\n```json\n{"high_level_description":"x","elements":[]}\n```'
      obj = extract_json(raw)              # tolerate fenced/prose-wrapped output
      assert obj["high_level_description"] == "x"
  ```
- Story 2 — *Manual checklist:* Given Ollama running locally, When I disconnect from the internet and run Path B, Then JSON is still produced.
- Story 3 — *pytest:* feed deliberately broken LLM output (missing `bbox`, coords as `[x,y,w,h]`) into the F5 validator and assert it raises/repairs per F5 rules.

**F3 feature-level acceptance test (E2E, manual):** Offline, type "a medieval knight raising a sword on a battlefield at dawn"; Path B emits schema-valid JSON; routed through F5 → compiler → F1 it generates a coherent image.

---

### F4 — F-PathC-Manual-JSON (paste externally authored JSON)

**Description.** A raw multiline text node where the user pastes structured JSON authored in an external chatbot (Claude/GPT). It is parsed and handed to the F5 validator, then compiled. No natural-language interpretation.

**Reuse vs build.** REUSE: a stock multiline `STRING` primitive can hold the text. BUILD (optional): a tiny "JSON In" node, or just route the string straight into the F5 validator node.

**User stories**
1. As a prompt engineer, I want to paste JSON from an external chatbot, so that I can iterate prompts outside ComfyUI.
2. As a user, I want clear parse errors on malformed paste, so that I can fix typos fast.

**Tests**
- Story 1 — *pytest:* a valid pasted JSON string round-trips: `parse(text) == json.loads(text)` and passes F5.
- Story 2 — *pytest:*
  ```python
  import pytest
  def test_invalid_json_raises():
      with pytest.raises(ValueError, match="Invalid JSON"):
          parse_manual_json("{ not json ]")
  ```

**F4 feature-level acceptance test (E2E, manual):** Paste a known-good JSON document, run through F5 → compiler → F1; image matches the document's layout/text.

---

### F5 — F-JSON-Schema-and-Validation (the shared contract)

**Description.** A pure validator/normalizer used by Paths A, B, and C. Enforces the §4 schema and the **bbox convention**: integers `0–1000`, order `[ymin,xmin,ymax,xmax]`, clamp to range, ensure `ymin<ymax` & `xmin<xmax`, **auto-detect 0–1 floats and rescale ×1000**, require `text_to_render` iff `type=="text"`, drop/flag `text_to_render` on `obj`. Also exposes the **compiler** that flattens valid JSON → a single descriptive prompt string for the local model.

**Reuse vs build.** BUILD: validator/normalizer/compiler (pure Python, no stock equivalent). This is the **most important unit-tested component**.

**User stories**
1. As an integrator, I want one validator shared by all three paths, so that behavior is identical regardless of input source.
2. As a user, I want out-of-range or inverted boxes auto-clamped, so that a slightly-off box still renders.
3. As a user, I want 0–1 normalized coords auto-rescaled to 0–1000, so that the most common mistake is handled gracefully.
4. As a user, I want `obj` vs `text` field rules enforced, so that the compiled prompt is well-formed.
5. As an integrator, I want a deterministic compiled prompt string, so that the model receives stable conditioning.

**Tests** (`tests-unit/comfy_extras_test/ideogram4_json_validation_test.py`)
```python
import pytest
from <module> import validate_schema, normalize_bbox, compile_prompt

# Story 2 — clamping & inversion
def test_bbox_clamped_to_0_1000():
    assert normalize_bbox([-50, 200, 1200, 900]) == [0, 200, 1000, 900]

def test_inverted_bbox_is_fixed():
    # ymin>ymax / xmin>xmax get swapped, not rejected
    assert normalize_bbox([600, 800, 100, 200]) == [100, 200, 600, 800]

# Story 3 — 0–1 auto-detect -> x1000
def test_normalized_floats_rescaled():
    assert normalize_bbox([0.1, 0.25, 0.6, 0.75]) == [100, 250, 600, 750]

def test_integers_left_alone():
    assert normalize_bbox([100, 250, 600, 750]) == [100, 250, 600, 750]

# Story 4 — type/field rules
def test_text_requires_text_to_render():
    with pytest.raises(ValueError, match="text_to_render"):
        validate_schema({"elements": [{"type": "text", "bbox": [0,0,100,100], "desc": "x"}]})

def test_obj_must_not_carry_text_to_render():
    out = validate_schema({"elements": [{"type": "obj", "bbox": [0,0,100,100],
                                         "desc": "x", "text_to_render": "oops"}]})
    assert "text_to_render" not in out["elements"][0]

def test_bad_type_rejected():
    with pytest.raises(ValueError, match="type"):
        validate_schema({"elements": [{"type": "shape", "bbox": [0,0,1,1], "desc": "x"}]})

# Story 5 — compiler determinism & content
def test_compile_is_deterministic():
    doc = {"high_level_description": "a city", "elements":
           [{"type": "text", "bbox": [0,0,200,200], "text_to_render": "OPEN", "desc": "neon"}]}
    assert compile_prompt(validate_schema(doc)) == compile_prompt(validate_schema(doc))

def test_compile_includes_high_level_and_text():
    doc = {"high_level_description": "a city street at night", "elements":
           [{"type": "text", "bbox": [0,0,200,200], "text_to_render": "OPEN", "desc": "neon"}]}
    p = compile_prompt(validate_schema(doc))
    assert "city street at night" in p and "OPEN" in p

# Story 1 — idempotent across paths (same validator)
def test_validate_idempotent():
    doc = {"high_level_description": "x", "elements": [{"type": "obj", "bbox": [10,10,90,90], "desc": "y"}]}
    once = validate_schema(doc)
    assert validate_schema(once) == once
```

**F5 feature-level acceptance test:** A single pytest module (above) covering clamp + invert + 0–1 rescale + type rules + deterministic compile passes under `python -m pytest tests-unit/comfy_extras_test/ideogram4_json_validation_test.py -q`.

---

### F6 — F-T2I-Mode (text-to-image via all three paths)

**Description.** Any of Path A/B/C → F5 → compiled prompt → `CLIPTextEncode` → F1 backend. One generation backend, three front ends. Negative prompt supported via a second `CLIPTextEncode` into `SamplerCustom`.

**Reuse vs build.** REUSE only (F1 + the path nodes). BUILD: none beyond the path nodes themselves.

**User stories**
1. As a user, I want all three paths to feed the same sampler, so that the backend is consistent.
2. As a user, I want a negative prompt, so that I can exclude content.
3. As a user, I want multi-element / typography scenes (signage, posters, panels) in one pass, so that layout holds together.

**Tests**
- Story 1 — *pytest:* given identical canonical JSON, Path A's compiled string == Path C's compiled string (same F5 compiler) — guarantees backend parity.
- Story 2 — *Manual checklist:* set a negative prompt; confirm excluded content is reduced.
- Story 3 — *Manual checklist:* a 3-region poster (title text + subtitle text + object) renders all strings legibly in one pass.

**F6 feature-level acceptance test (E2E, manual):** The same scene authored via Path A and via Path C yields visually equivalent compositions, confirming the front ends converge on one backend.

---

### F7 — F-I2I-Restyle-Mode (global style transmutation)

**Description.** A base image + prompt restyles the **whole frame** (e.g. photo → anime), preserving subject orientation. This is a **global restyle**, **not** a regional mask editor. Implemented as standard latent img2img: `LoadImage → VAEEncode → (denoise < 1.0 via SamplerCustom) → VAEDecode`, with the prompt from any of Paths A/B/C.

> **Reality note:** the *local* Ideogram 4 model path here is **standard latent img2img** (encode base image, partial denoise). There is **no dedicated Ideogram I2I node locally**. The cloud `IdeogramV3` node has image+mask editing, but that is the **cloud** backend and is mask-based, which is explicitly out of scope for this global-restyle feature.

**Reuse vs build.** REUSE: `LoadImage`, `VAEEncode`, `SamplerCustom` (with start/end sigma or a denoise-trimmed sigma set from `Ideogram4Scheduler`), `VAEDecode`, `SamplerCustomAdvanced` + `SplitSigmas`. BUILD: optionally a small "denoise → sigma trim" helper if not using `SplitSigmas`.

**User stories**
1. As a user, I want to feed a base photo + a style prompt and restyle the whole image, so that I can transmute photos into other styles.
2. As a user, I want to control restyle strength (denoise), so that I trade fidelity vs. transformation.
3. As a user, I want it to be clear this is global (not a region/mask editor), so that I don't expect inpainting.

**Tests**
- Story 2 — *pytest* on the **sigma-trimming math** (pure): given a full sigma schedule and a denoise fraction, the trimmed schedule starts at the correct index and still ends at 0.
  ```python
  def test_denoise_trim_starts_at_right_index():
      full = ideogram4_sigmas(20, 1024, 1024, 0.0, 1.75)
      trimmed = trim_sigmas_for_denoise(full, denoise=0.6)
      assert float(trimmed[-1]) == 0.0
      assert trimmed.shape[0] < full.shape[0]
  ```
- Story 1 & 3 — *Manual checklist:* Given a photo and prompt "anime illustration", When denoise≈0.6, Then the whole frame restyles while pose/orientation is preserved; confirm no mask input is required or used.

**F7 feature-level acceptance test (E2E, manual):** A real photo + restyle prompt produces a globally restyled image at denoise≈0.6 that keeps subject orientation, with no mask node in the graph.

---

## 6. Build vs. Reuse Summary

**REUSE (existing ComfyUI nodes):**
- Loaders: `UNETLoader` ("Load Diffusion Model"), `CLIPLoader` (`type=ideogram4`), `VAELoader`, `CheckpointLoaderSimple` (if a combined checkpoint exists).
- Encoding/sampling: `CLIPTextEncode`, **`Ideogram4Scheduler`** (ships in v0.24.1), `KSamplerSelect`, `SamplerCustom` / `SamplerCustomAdvanced` (+ `SplitSigmas`), `EmptyLatentImage` / `EmptySD3LatentImage`, `VAEDecode`, `VAEEncode`, `LoadImage`, `SaveImage`.
- Regional conditioning: `ConditioningSetArea`, `ConditioningSetAreaPercentage`, `ConditioningSetMask`, `ConditioningCombine` (all in `nodes.py`).
- Community (only where genuinely useful): **ComfyUI-Ollama** (Path B local LLM), **ComfyUI-KJNodes** / **ComfyUI-Impact-Pack** (canvas-widget reference for Path A), **rgthree-comfy** (graph ergonomics/grouping).

**BUILD (new custom nodes):**
- **F2** Region Builder canvas widget (+ pure `build_region_json` / `bbox_to_area_pct` / `compile_prompt` helpers).
- **F5** JSON validator/normalizer + compiler (the shared contract; most heavily unit-tested).
- **F3** (optional) thin Ollama-wrapper / system-prompt-injector node.
- **F4** (optional) tiny "JSON In" node (or reuse a stock multiline string → F5).

> **Cloud-only / out of scope locally:** native `json_prompt` to the Ideogram cloud API (would require extending `IdeogramV4`); the local model does not consume JSON natively.

---

## 7. Build Order / Milestones

1. **M1 — Backend proof (F1).** Place weights, wire `UNETLoader` + `CLIPLoader(ideogram4)` + `VAELoader` + `Ideogram4Scheduler` + `SamplerCustom`; generate from a plain prompt on MPS bf16. Land `nodes_ideogram4_test.py` (scheduler math). *Exit:* one-pass 1024² image under 64 GB.
2. **M2 — Schema core (F5).** Implement validator/normalizer/compiler + full pytest suite (clamp, invert, 0–1 rescale, type rules, deterministic compile). *Exit:* `ideogram4_json_validation_test.py` green.
3. **M3 — Manual & external JSON (F4).** Wire paste → F5 → compiler → F1. *Exit:* pasted JSON renders.
4. **M4 — Region Builder (F2).** Canvas widget emitting JSON + compiled prompt; optional `ConditioningSetAreaPercentage` export. *Exit:* drawn layout renders with legible text.
5. **M5 — Local LLM parser (F3).** Ollama-driven NL→JSON → F5. *Exit:* offline sentence → coherent image.
6. **M6 — Modalities (F6, F7).** Confirm T2I path parity; add I2I global restyle via latent img2img + sigma trim. *Exit:* path-parity check + restyle acceptance pass.

---

## 8. Verification Snapshot (this repo, v0.24.1)

- Local model: `comfy/ldm/ideogram4/model.py` — `Ideogram4Transformer2DModel`, 34 layers, emb 4608, in_channels 128, llm_features 53248. **Exists.**
- Text encoder: `comfy/text_encoders/ideogram4.py` — Qwen3-VL-8B, 13-layer tap → 53248-dim. Plain-text in; weights disabled.
- Scheduler node: `comfy_extras/nodes_ideogram4.py` — `Ideogram4Scheduler` (steps/width/height/mu/std → SIGMAS).
- Registration: `supported_models.Ideogram4` (mem factor 11.6, bf16/fp32, Flux2 latent), `model_detection.py:818`, `CLIPType.IDEOGRAM4` (`sd.py:1601`), `CLIPLoader` dropdown includes `ideogram4` (`nodes.py:972`).
- Cloud nodes: `comfy_api_nodes/nodes_ideogram.py` (`IdeogramV1..V4`); `IdeogramV4Request.json_prompt` exists in `apis/ideogram.py` but is **not exposed** by the V4 node.
- **fp8:** generic `UNETLoader` option only; no Ideogram-specific fp8 path; **not recommended on MPS.**
- **Parameter count / license:** not in code — *per upstream model card (verify).*
