# Z-Image Turbo — standalone workflow

**Date:** 2026-08-03
**Status:** implemented and verified — see "As built" at the end for deviations

## Goal

Make Z-Image Turbo runnable in this ComfyUI install as a text-to-image option:
weights on disk, a working workflow JSON pair, and a verified render on MPS.

Existing poster jobs (Binary Veritas, Demotivator, El Grande) are **not** touched.
Wiring Z-Image into those drivers is deliberately deferred to a later change.

## Background

Core ComfyUI in this checkout already supports Z-Image. Nothing in `comfy/` or
`comfy_extras/` needs to change:

- `comfy/text_encoders/z_image.py` — `ZImageTokenizer`, `ZImageTEModel` (Qwen3-4B)
- `comfy_extras/nodes_zimage.py` — `TextEncodeZImageOmni` (image-edit / Omni path)
- `comfy/supported_models.py:1169` — `ZImage(Lumina2)`, and `ZImagePixelSpace` at 1195
- `comfy/sd.py:1597` — text encoder auto-detected from `TEModel.QWEN3_4B`

Two facts drive the design:

1. `ZImage` extends `Lumina2`, which sets `latent_format = latent_formats.Flux`
   (`comfy/supported_models.py:1153`). Z-Image needs the **Flux1 16-channel VAE**.
   The `flux2-vae.safetensors` already in `models/vae/` is a different VAE and
   will not work.
2. `ZImage.supported_inference_dtypes` is `[bfloat16, float32]`. bf16 is the
   native path; fp8 would depend on the local MPS fp8_scaled patch. This design
   uses bf16.

`ZImagePixelSpace` is a separate pixel-space model and is out of scope.

## Deliverables

### 1. Weights

| Destination | File | Approx size |
|---|---|---|
| `models/diffusion_models/` | `z-image-turbo-bf16.safetensors` | ~12.5 GB |
| `models/text_encoders/` | `qwen_3_4b.safetensors` (bf16) | ~8 GB |
| `models/vae/` | `ae.safetensors` (Flux1 16-ch VAE) | ~335 MB |

Source: Comfy-Org Hugging Face mirrors.

**Exact repo paths must be confirmed with an HTTP HEAD request before
downloading.** Do not hardcode a URL from memory. If a HEAD returns anything
other than 200 with a plausible `content-length`, stop and report the URL rather
than downloading a 404 page.

Filenames above are the on-disk names this project uses; if an upstream filename
differs, download to the name in this table so the workflow JSON stays stable.

### 2. Workflow files

New directory `workflows/z_image/`, following the existing `workflows/krea2/`
pattern of shipping both forms:

- `z_image_turbo_t2i_api.json` — flat API-format graph with string node keys and
  a `%%PROMPT%%` placeholder, matching the shape of
  `workflows/binary_veritas_api.json` so a future driver can substitute the
  prompt with a single key lookup.
- `z_image_turbo_t2i_workflow.json` — UI-loadable graph for the ComfyUI editor.

Graph:

```
UNETLoader(z-image-turbo-bf16.safetensors, weight_dtype=default)
  -> ModelSamplingAuraFlow(shift=3.0)
       -> KSampler(steps=8, cfg=1.0, sampler=euler, scheduler=simple, denoise=1.0)
CLIPLoader(qwen_3_4b.safetensors)
  -> CLIPTextEncode(text="%%PROMPT%%")            [positive]
  -> CLIPTextEncode(text="")                      [negative, empty]
EmptyLatentImage(1024, 1024, batch=1)
KSampler -> VAEDecode(vae=VAELoader(ae.safetensors)) -> SaveImage(prefix="ZImage/z_image")
```

Design notes:

- Z-Image Turbo is a distilled model: **cfg 1.0, ~8 steps**. No `CFGOverride`
  node, unlike the Ideogram 4 graphs.
- An empty negative `CLIPTextEncode` is still wired because `KSampler` requires a
  negative input; at cfg 1.0 it has no effect on the result.
- `shift=3.0` matches `ZImage.sampling_settings` in `supported_models.py`.
- Single UNET loader. The Ideogram 4 graphs load a separate unconditional model;
  Z-Image has no such second checkpoint.
- `TextEncodeZImageOmni` is **not** used. That node exists for the image-edit /
  reference-image path and expects vision tokens; plain t2i uses `CLIPTextEncode`,
  which routes through `ZImageTokenizer`'s default llama template.
- `CLIPLoader`'s `type` field: the text encoder is detected from the checkpoint
  (`TEModel.QWEN3_4B`), not from this field, but the field must be set to a value
  that is neither `flux` nor `flux2` — those divert to the Klein text encoder
  (`comfy/sd.py:1598`). Confirm the accepted enum values against the live
  `/object_info` response when building the JSON.

### 3. Verification

A render must actually succeed before this is called done:

1. Start the ComfyUI server.
2. POST `z_image_turbo_t2i_api.json` (with `%%PROMPT%%` substituted) to `/prompt`.
3. Poll `/history/{prompt_id}` until completion.
4. Confirm a PNG lands in `output/ZImage/`.
5. Record wall-clock time for 1024x1024 at 8 steps on MPS.

Expected failure modes, and what each means:

- Model detector does not match `ZImage` — wrong checkpoint variant downloaded.
- VAE channel mismatch on decode — `flux2-vae` got used instead of `ae.safetensors`.
- Text encoder loads as Klein — `CLIPLoader` `type` was set to `flux`/`flux2`.

Report the failure; do not paper over it by swapping nodes until something runs.

## Out of scope

- No changes to `comfy/`, `comfy_extras/`, or `nodes.py`.
- No changes to `scripts/binary_veritas_generate.py`, `scripts/demotivator_generate.py`,
  or any existing workflow JSON.
- No launchd job, no `jobctl.sh` registration.
- No fp8_scaled variant.
- No `ZImagePixelSpace` / Omni image-edit workflow.

## As built (2026-08-03)

Implemented and verified. Deviations from the design above:

**Filenames.** Upstream names were kept rather than the hyphenated names in the
weights table: `z_image_turbo_bf16.safetensors`, `qwen_3_4b.safetensors`,
`ae.safetensors`. All three came from `Comfy-Org/z_image_turbo` under
`split_files/`, and all three landed byte-exact against their HEAD
`content-length` (12309866400 / 8044982048 / 335304388).

**Latent node.** `EmptySD3LatentImage`, not `EmptyLatentImage`. The Flux VAE
latent is 16-channel; `EmptyLatentImage` emits 4-channel and fails at decode.

**CLIPLoader type.** Set to `stable_diffusion`. There is no `z_image` entry in
the `CLIPLoader` type enum (`nodes.py:972`) — the design's instruction to check
`/object_info` was right to be cautious. The Qwen3-4B branch at `comfy/sd.py:1597`
selects the Z-Image encoder for any `clip_type` that is not `flux`/`flux2`, so
the default value works.

**Files added:**

- `workflows/z_image/z_image_turbo_t2i_api.json`
- `workflows/z_image/z_image_turbo_t2i_workflow.json`

**Measured on MPS, 1024x1024, 8 steps, cfg 1.0, euler/simple, shift 3.0:**

- 117.4s cold (includes loading the 12.3GB UNET and 8.0GB text encoder)
- 93.3s warm (models resident)

Note that re-submitting an identical prompt *and* seed returns in ~3s with no
image in the history outputs — that is ComfyUI's execution cache, not a real
render. Vary the seed when timing.

