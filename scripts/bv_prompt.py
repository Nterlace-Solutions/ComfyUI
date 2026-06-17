#!/usr/bin/env python3
"""Generate one on-brand Binary Veritas image prompt via `claude -p`."""
import subprocess
import sys

CLAUDE_BIN = "/Users/nterlace/.local/bin/claude"

BRAND_BRIEF = (
    "Binary Veritas is a tech / AI / data brand. Its visual identity: dark "
    "backgrounds, glowing data and circuitry, abstract binary and 'truth' "
    "themes, sleek futuristic composition, high contrast, cinematic lighting. "
    "Write ONE vivid image-generation prompt (a single line, no quotes, no "
    "preamble, no markdown) for a striking, recognizably on-brand Binary "
    "Veritas image. Vary the subject each time. End with: "
    "'Binary Veritas brand, vertical phone wallpaper composition'."
)

# Rotating fallbacks if claude is unavailable; varied so repeated failures differ.
FALLBACKS = [
    "a glowing blue binary data stream coalescing into a human eye, dark cyber "
    "background, fine circuitry, volumetric light, cinematic, high contrast, "
    "Binary Veritas brand, vertical phone wallpaper composition",
    "a towering monolith of cascading green code in a black void, refracted "
    "neon edges, particles of light, ultra-detailed, cinematic, Binary Veritas "
    "brand, vertical phone wallpaper composition",
    "an abstract neural network of luminous nodes over a dark grid horizon, "
    "teal and violet glow, depth of field, futuristic, Binary Veritas brand, "
    "vertical phone wallpaper composition",
    "a crystalline AI core pulsing with binary light inside a dark data center, "
    "reflective floor, cinematic rim light, high contrast, Binary Veritas brand, "
    "vertical phone wallpaper composition",
]


def _fallback(seed: int) -> str:
    return FALLBACKS[seed % len(FALLBACKS)]


def generate_prompt(fallback_seed: int = 0) -> str:
    """Return a prompt string; never raises."""
    try:
        out = subprocess.run(
            [CLAUDE_BIN, "-p", BRAND_BRIEF, "--model", "haiku"],
            capture_output=True, text=True, timeout=120,
        )
        text = (out.stdout or "").strip().strip('"').strip()
        # Guard against refusals / empty / multi-paragraph noise.
        if out.returncode == 0 and 20 <= len(text) <= 1200 and "\n\n" not in text:
            return " ".join(text.split())
    except Exception:
        pass
    return _fallback(fallback_seed)


if __name__ == "__main__":
    print(generate_prompt())
    sys.exit(0)
