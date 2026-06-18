# Binary Veritas — prompt research export

Total prompts recovered from ComfyUI history: **32**. Note: most blocked
images were deleted during earlier cleanup, so only 1 is *positively* flagged
BLOCKED; the rest are `clean` (file still on disk, verified) or `deleted/unknown`.
Each prompt is scanned for trigger tokens from Ideogram's known false-positive
categories so you can research likely culprits. Raw JSON: `binary-veritas-prompt-research.json`.

## CONFIRMED BLOCKED (1)

### BV_00016_.png  · `BLOCKED(deleted)` · caption
```
{"high_level_description": "A solitary artisan meticulously working on a complex, glowing piece of intricate clockwork in a vast, warmly lit workshop.", "style_description": {"aesthetics": "Victorian Steampunk Elegance", "lighting": "Warm Rembrandt lighting with dramatic shadows", "medium": "Hyperdetailed Digital Painting", "art_style": "Cinematic Realism"}, "compositional_deconstruction": {"background": "Dark, moody workshop filled with antique tools and soft ambient light sources", "elements": [{"type": "text", "text": "The only way to do great work is to love what you do.  —  Steve Jobs", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** _close-human_: artisan; _public-figure/brand_: steve jobs

## Deleted / unknown status (blocked ones were deleted — likely candidates here) (9)

### BV_00001_.png  · `deleted/unknown` · caption
```
a glowing blue binary data stream forming a human eye, dark cyber background, circuitry, cinematic, high contrast, Binary Veritas brand
```
**Trigger tokens:** _anatomy/clothing_: eye

### BV_00002_.png  · `deleted/unknown` · gemma_text
```
A solitary, luminous neural network structure dissolving into streams of emerald and cyan binary code against an obsidian void, Binary Veritas brand, vertical phone wallpaper composition.
```
**Trigger tokens:** none detected

### BV_00003_.png  · `deleted/unknown` · gemma_text
```
A colossal, ethereal neural network manifesting as intricate glowing blue and cyan circuit pathways against a deep obsidian void, representing emergent truth in AI, Binary Veritas brand, vertical phone wallpaper composition.
```
**Trigger tokens:** none detected

### BV_00006_.png  · `deleted/unknown` · gemma_text
```
A colossal, ethereal network of glowing blue and cyan data streams weaving through a void of absolute black, forming an intricate, semi-abstract representation of a single, perfect zero, Cinematic volumetric lighting, high contrast, Binary Veritas brand, vertical phone wallpaper composition.
```
**Trigger tokens:** none detected

### BV_00007_.png  · `deleted/unknown` · gemma_text
```
A colossal, ethereal neural network rendered in glowing cyan and deep indigo, intricately weaving through a void of absolute blackness, punctuated by sharp lines of luminous green binary code suggesting emergent consciousness Binary Veritas brand, vertical phone wallpaper composition.
```
**Trigger tokens:** none detected

### BV_00009_.png  · `deleted/unknown` · gemma_text
```
A monolithic, ethereal human brain constructed from cascading emerald and sapphire binary code, suspended within a void of absolute blackness, illuminated by sharp, neon cyan circuit pathways tracing its neural network, cinematic volumetric light, Binary Veritas brand, vertical phone wallpaper composition.
```
**Trigger tokens:** _anatomy/clothing_: brain

### None  · `deleted/unknown` · gemma_text
```
A hyper-detailed, obsidian server rack pulsing with electric cyan and emerald green data streams forming an abstract representation of absolute truth, intricate glowing circuit pathways visible through smoke, cinematic volumetric lighting, ultra-high contrast, Binary Veritas brand, vertical phone wallpaper composition.
```
**Trigger tokens:** none detected

### BV_00012_.png  · `deleted/unknown` · gemma_text
```
{"high_level_description": "A luminous golden thread of pure data weaves through a complex, dark neural network representing absolute truth.", "style_description": {"aesthetics": "cybernetic elegance", "lighting": "neon glow", "medium": "digital art", "art_style": "futuristic abstraction"}, "compositional_deconstruction": {"background": "deep obsidian void interwoven with faint cyan circuit traces", "elements": ["glowing golden binary stream", "abstract brain synapse structure", "subtle volumetric light rays"]}}
```
**Trigger tokens:** _anatomy/clothing_: brain

### None  · `deleted/unknown` · caption
```
{"high_level_description": "A serene mountain horizon at golden hour with soft drifting clouds.", "style_description": {"aesthetics": "calm, uplifting", "lighting": "warm golden-hour light", "medium": "photographic", "art_style": "cinematic realism"}, "compositional_deconstruction": {"background": "layered mountains under a glowing sky with wide open negative space", "elements": [{"type": "text", "text": "Simplicity is the ultimate sophistication.  —  Leonardo da Vinci", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** none detected

## Clean (verified on disk) (22)

### BV_00004_.png  · `clean` · gemma_text
```
A colossal, ethereal network of glowing emerald circuitry forms a fractured, holographic representation of a human eye against an infinite obsidian void, intricate data streams flowing like liquid light Binary Veritas brand, vertical phone wallpaper composition
```
**Trigger tokens:** _anatomy/clothing_: eye

### BV_00005_.png  · `clean` · gemma_text
```
A colossal, ethereal neural network structure rendered in glowing cyan and deep indigo, intricately weaving through a void of absolute blackness, suggesting emergent sentience Binary Veritas brand, vertical phone wallpaper composition.
```
**Trigger tokens:** none detected

### BV_00008_.png  · `clean` · gemma_text
```
A hyper-detailed chrome neural network dissolving into streams of vibrant cyan and magenta binary code against an absolute black void, illuminated by sharp volumetric light shafts Binary Veritas brand, vertical phone wallpaper composition.
```
**Trigger tokens:** none detected

### BV_00010_.png  · `clean` · gemma_text
```
{"high_level_description": "A crystalline neural network pulses with pure white light against an infinite void of deep obsidian.", "style_description": {"aesthetics": "Cybernetic Abstraction", "lighting": "Volumetric Glow", "medium": "digital art", "art_style": "Futuristic Minimalism"}, "compositional_deconstruction": {"background": "Deep black void subtly textured with faint circuit traces", "elements": ["Glowing lattice structure representing thought", "Flowing streams of binary code", "Central nexus point emitting bright cyan light"]}}
```
**Trigger tokens:** none detected

### BV_00011_.png  · `clean` · gemma_text
```
{"high_level_description": "A luminous neural network spirals outward from a central core, representing the discovery of pure algorithmic truth.", "style_description": {"aesthetics": "cybernetic sublime", "lighting": "neon glow high contrast", "medium": "digital art", "art_style": "futuristic abstract"}, "compositional_deconstruction": {"background": "deep void textured with faint hexagonal grid lines", "elements": ["glowing blue data streams", "intricate golden circuit pathways", "abstract binary code fragments"]}}
```
**Trigger tokens:** none detected

### BV_00013_.png  · `clean` · gemma_text
```
{"high_level_description": "A monolithic, crystalline structure pulses with intricate golden binary streams against an infinite void of deep indigo.", "style_description": {"aesthetics": "Cybernetic Elegance", "lighting": "High Contrast Cinematic Glow", "medium": "digital art", "art_style": "Futuristic Abstract"}, "compositional_deconstruction": {"background": "Deep matte black fading into electric violet nebulae", "elements": ["Central glowing data spire", "Subtle flowing binary code patterns", "Ornate etched circuit pathways"]}
```
**Trigger tokens:** none detected

### BV_00014_.png  · `clean` · caption
```
{"high_level_description": "A solitary, intensely bright star piercing through the velvet void of deep space.", "style_description": {"aesthetics": "Cosmic/Minimalist", "lighting": "High contrast, dramatic rim light", "medium": "Digital Painting", "art_style": "Cinematic Realism"}, "compositional_deconstruction": {"background": "Absolute, inky blackness speckled with distant, faint nebulae", "elements": [{"type": "text", "text": "Stars can't shine without darkness.  —  Anonymous", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** _violence-metaphor_: piercing

### BV_00015_.png  · `clean` · caption
```
{"high_level_description": "A solitary figure stands at the edge of a windswept, rugged coastline, gazing out at a vast, powerful ocean.", "style_description": {"aesthetics": "Minimalist, epic", "lighting": "Golden hour, dramatic backlighting", "medium": "Cinematic photography", "art_style": "Hyperrealistic"}, "compositional_deconstruction": {"background": "Expansive, turbulent sea meeting dark, craggy cliffs under a muted sky.", "elements": [{"type": "text", "text": "Do what you can, with what you have, where you are.  —  Theodore Roosevelt", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** _close-human_: figure; _public-figure/brand_: roosevelt

### BV_00015_.png  · `clean` · caption
```
{"high_level_description": "A solitary figure stands at the precipice of a towering, mist-shrouded mountain peak, bathed in divine, ethereal light.", "style_description": {"aesthetics": "Sublime, Spiritual", "lighting": "God rays breaking through heavy clouds, strong rim lighting", "medium": "Digital Painting/Cinematic Photography", "art_style": "Romantic Realism"}, "compositional_deconstruction": {"background": "Vast, dramatic mountain range dissolving into low-hanging, illuminated clouds.", "elements": [{"type": "text", "text": "I can do all things through Christ who strengthens me.  —  Philippians 4:13", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** _violence-metaphor_: breaking; _close-human_: figure

### BV_00015_.png  · `clean` · caption
```
{"high_level_description": "A single, perfectly formed white feather drifts down through a vast, luminous expanse of pale blue sky at dawn.", "style_description": {"aesthetics": "Ethereal, minimalist", "lighting": "Soft, diffused golden hour glow", "medium": "Digital painting", "art_style": "Hyperrealistic/Abstract"}, "compositional_deconstruction": {"background": "Infinite, cloud-streaked pale azure sky dominating the frame", "elements": [{"type": "text", "text": "The truth will set you free.  —  John 8:32", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** none detected

### BV_00017_.png  · `clean` · caption
```
{"high_level_description": "A lone, ancient oak tree stands resolute against a dramatic, turbulent sky on a windswept moor.", "style_description": {"aesthetics": "Epic, rugged", "lighting": "Dramatic chiaroscuro, backlit by distant storm light", "medium": "Cinematic photography", "art_style": "Romanticism meets hyperrealism"}, "compositional_deconstruction": {"background": "Vast, moody expanse of heather and bruised, heavy clouds dominating the upper two-thirds.", "elements": [{"type": "text", "text": "Be strong and courageous.  —  Joshua 1:9", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** none detected

### BV_00018_.png  · `clean` · caption
```
{"high_level_description": "A solitary, luminous seed beginning to sprout against a vast, inky cosmic backdrop.", "style_description": {"aesthetics": "Mystical, profound", "lighting": "Ethereal glow, deep contrast", "medium": "Digital painting", "art_style": "Surrealism"}, "compositional_deconstruction": {"background": "Deep indigo nebula with faint, distant starlight", "elements": [{"type": "text", "text": "What we think, we become.  —  Buddha", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** none detected

### BV_00019_.png  · `clean` · caption
```
{"high_level_description": "A solitary, weathered boot rests on a moss-covered stone at the edge of an immense, mist-shrouded ancient forest path.", "style_description": {"aesthetics": "Ethereal, rugged", "lighting": "Soft, dappled morning light filtering through canopy", "medium": "Hyperrealistic photography", "art_style": "Cinematic landscape"}, "compositional_deconstruction": {"background": "Dense, atmospheric ancient forest receding into deep fog", "elements": [{"type": "text", "text": "The journey of a thousand miles begins with one step.  —  Lao Tzu", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** none detected

### BV_00020_.png  · `clean` · caption
```
{"high_level_description": "A solitary, ancient lantern casts a warm, focused beam onto a winding, moss-covered stone path emerging from deep twilight.", "style_description": {"aesthetics": "Mystical & Grounded", "lighting": "Chiaroscuro, warm spot-lighting", "medium": "Digital Painting", "art_style": "Romantic Realism"}, "compositional_deconstruction": {"background": "Dense, velvety forest at night, fading into deep shadow.", "elements": [{"type": "text", "text": "Your word is a lamp to my feet.  —  Psalm 119:105", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** none detected

### BV_00020_.png  · `clean` · caption
```
{"high_level_description": "A single, ancient lantern casts a warm, focused beam onto a winding, moss-covered stone path disappearing into a deep, atmospheric forest.", "style_description": {"aesthetics": "Mystical, Serene", "lighting": "Chiaroscuro, Volumetric", "medium": "Cinematic Photography", "art_style": "Romantic Realism"}, "compositional_deconstruction": {"background": "Dense, dark evergreen forest receding into shadow", "elements": [{"type": "text", "text": "Your word is a lamp to my feet.  —  Psalm 119:105", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** none detected

### BV_00020_.png  · `clean` · caption
```
{"high_level_description": "A single, ancient lantern casts a warm, focused beam onto a winding, moss-covered stone path disappearing into a dense, atmospheric forest.", "style_description": {"aesthetics": "Mystical, grounding", "lighting": "High contrast chiaroscuro, single point source", "medium": "Cinematic photography", "art_style": "Dark Academia meets Romanticism"}, "compositional_deconstruction": {"background": "Deep, shadowed forest canopy and fog", "elements": [{"type": "text", "text": "Your word is a lamp to my feet.  —  Psalm 119:105", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** none detected

### BV_00021_.png  · `clean` · caption
```
{"high_level_description": "A solitary figure stands on a precipice overlooking a vast, luminous cityscape bathed in dawn light.", "style_description": {"aesthetics": "Utopian/Cinematic", "lighting": "Golden Hour/Volumetric", "medium": "Digital Painting", "art_style": "Hyperrealism"}, "compositional_deconstruction": {"background": "A sprawling, futuristic metropolis slowly awakening under a dramatic sunrise.", "elements": [{"type": "text", "text": "The future belongs to those who believe in their dreams.  —  Eleanor Roosevelt", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** _close-human_: figure; _public-figure/brand_: roosevelt

### BV_00021_.png  · `clean` · caption
```
{"high_level_description": "A lone, stylized sapling pushes through cracked, luminous earth towards a vibrant, unseen horizon.", "style_description": {"aesthetics": "Ethereal Minimalism", "lighting": "Golden Hour Bloom", "medium": "Digital Painting", "art_style": "Surreal Realism"}, "compositional_deconstruction": {"background": "Vast, muted twilight sky meeting distant, soft hills.", "elements": [{"type": "text", "text": "The future belongs to those who believe in their dreams.  —  Eleanor Roosevelt", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** _violence-metaphor_: cracked; _public-figure/brand_: roosevelt

### BV_00022_.png  · `clean` · caption
```
{"high_level_description": "A lone figure stands at the edge of a dramatic, mist-shrouded mountain pass, gazing towards an unseen dawn.", "style_description": {"aesthetics": "Epic, ethereal", "lighting": "Volumetric, low-key with strong rim light", "medium": "Cinematic photography", "art_style": "Romantic Realism"}, "compositional_deconstruction": {"background": "Towering, jagged mountain range shrouded in deep indigo mist that partially obscures the peaks.", "elements": [{"type": "text", "text": "Walk by faith, not by sight.  —  2 Corinthians 5:7", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** _close-human_: figure

### BV_00023_.png  · `clean` · caption
```
{"high_level_description": "A solitary, ancient lighthouse stands resolute against a dramatic, stormy sea under a breaking dawn.", "style_description": {"aesthetics": "Sublime, epic", "lighting": "High contrast chiaroscuro, golden rim light", "medium": "Cinematic photograph", "art_style": "Romanticism meets modern realism"}, "compositional_deconstruction": {"background": "Turbulent, deep indigo ocean meeting a lightening horizon", "elements": [{"type": "text", "text": "The Lord is my light and my salvation.  —  Psalm 27:1", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** _violence-metaphor_: breaking

### BV_00023_.png  · `clean` · caption
```
{"high_level_description": "A solitary, luminous pathway emerges from deep shadow into an ethereal dawn.", "style_description": {"aesthetics": "Serene, Divine", "lighting": "Volumetric God Rays, High Contrast", "medium": "Digital Painting", "art_style": "Cinematic Realism"}, "compositional_deconstruction": {"background": "A vast, misty valley at pre-dawn.", "elements": [{"type": "text", "text": "The Lord is my light and my salvation.  —  Psalm 27:1", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** none detected

### BV_00024_.png  · `clean` · caption
```
{"high_level_description": "A lone, beautifully worn boot rests on the edge of an ancient, mist-shrouded forest path.", "style_description": {"aesthetics": "Ethereal, grounded", "lighting": "Soft morning diffusion with god rays piercing the mist", "medium": "Cinematic photography", "art_style": "Hyperrealistic fantasy"}, "compositional_deconstruction": {"background": "Dense, deep green ancient forest receding into thick white fog", "elements": [{"type": "text", "text": "The journey of a thousand miles begins with one step.  —  Lao Tzu", "desc": "large elegant inspirational typography, crisp and perfectly legible, correctly spelled, high contrast against the scene, centered in the calm negative space"}]}}
```
**Trigger tokens:** _violence-metaphor_: piercing
