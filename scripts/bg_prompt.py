#!/usr/bin/env python3
"""Scene-prompt generation for the background generator.

A subject pool is not optional: left free, gemma converges hard on a single
template. Binary Veritas needed the same treatment for exactly this reason.
Entries favour wide, deep-perspective scenes with distributed interest, which
suit an 8:3 canvas spanning a 3x2 monitor wall.
"""
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import scripts.bg_comfy as comfy  # noqa: E402
from scripts import jobcfg  # noqa: E402

CFG = jobcfg.load("background")

GEMMA = CFG.get("gemma", "gemma4_e4b_it_fp8_scaled.safetensors")

SUBJECT_POOL = CFG.get("subject_pool", [
    "an enormous space battle between capital ships above a ringed planet",
    "a fleet of warships emerging from a glowing nebula",
    "a vast futuristic city at dusk seen from a high vantage point",
    "a neon megacity in rain, layered elevated roadways receding to the horizon",
    "a sprawling farmhouse and plantation across rolling cultivated fields",
    "an old farmhouse with barns and orchards under an immense sky",
    "a colossal orbital shipyard assembling a starship",
    "a ruined megastructure half-buried in desert sand",
    "an abandoned arcology overgrown with forest",
    "a coastal city at night seen from across the water",
    "a canyon system at golden hour with a river far below",
    "a mountain range above a sea of cloud at sunrise",
    "a terraced valley of rice paddies stepping down to a river",
    "a lighthouse coast under an aurora",
    "an alien jungle with immense trees and shafts of light",
    "a desert of dunes with a distant caravan and long shadows",
])

FALLBACK = (
    "a vast futuristic city at dusk seen from a high vantage point, "
    "wide panoramic view, immense depth, rich colour, no text"
)

INSTRUCTION = CFG.get("instruction", (
    "You write image prompts for an extremely wide panoramic wallpaper that "
    "spans six monitors (aspect ratio 8:3). Given a subject, write ONE vivid "
    "prompt of 30 to 60 words describing that scene.\n\n"
    "Use THIS subject: {subject}\n\n"
    "Requirements:\n"
    "- Wide, deep perspective with interest distributed across the whole frame, "
    "not concentrated in the centre.\n"
    "- Be specific about light, weather, colour and scale.\n"
    "- The scene must contain NO text, words, letters, numbers, signage, logos "
    "or typography of any kind. End the prompt with 'no text'.\n"
    "- Output ONLY the prompt itself. No preamble, no quotes, no explanation."
))

# Below this many characters, gemma clearly did not answer the question.
MIN_PROMPT_CHARS = 20


def scene_prompt(seed: int, subject: str | None = None) -> str:
    """Ask gemma for a scene prompt. Falls back to a constant on any failure.

    The subject is chosen from the pool by a seeded RNG, so the same seed picks
    the same subject and a run stays reproducible.
    """
    subject = subject or random.Random(seed).choice(SUBJECT_POOL)
    graph = {
        "clip": {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": GEMMA, "type": "ideogram4", "device": "default"},
        },
        "gen": {
            "class_type": "TextGenerate",
            "inputs": {
                "clip": ["clip", 0],
                "prompt": INSTRUCTION.format(subject=subject),
                "max_length": 256,
                "sampling_mode": "on",
                "sampling_mode.temperature": 1.0,
                "sampling_mode.top_k": 64,
                "sampling_mode.top_p": 0.95,
                "sampling_mode.min_p": 0.05,
                "sampling_mode.repetition_penalty": 1.05,
                "sampling_mode.seed": seed,
                "thinking": False,
                "use_default_template": True,
            },
        },
        "out": {"class_type": "PreviewAny", "inputs": {"source": ["gen", 0]}},
    }
    try:
        pid = comfy.submit(graph)
    except Exception:
        return FALLBACK
    outs = comfy.poll(pid, tries=96, interval=5)
    if not outs:
        return FALLBACK
    text = (outs.get("out", {}).get("text") or [""])[0].strip()
    return text if len(text) >= MIN_PROMPT_CHARS else FALLBACK
