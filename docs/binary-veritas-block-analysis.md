# Binary Veritas — blocked-image analysis (2026-06-24)

Recovered **28 safety-blocked renders** (all auto-re-rolled, so none reached the
gallery) by correlating `BLOCKED` log timestamps to ComfyUI history captions, and
compared them against **96 clean renders**.

## Key conclusion: blocks are mostly stochastic (seed-driven)
The same quotes/scenes appear in BOTH blocked and clean sets — e.g. *"Your word is a
lamp to my feet"*, *"I can do all things through Christ"*, and *"Fall seven times,
stand up eight"* each blocked ~4 times yet also rendered cleanly. The most common
tokens (cinematic 82% vs 74%, golden hour 46% vs 45%, mist, ethereal) are equally
frequent in both — so they are NOT triggers. A fresh noise seed clears the block,
which is why the auto-re-roll is the right fix.

## The modest real content bias (over-represented in blocked vs clean)
| Motif | Blocked | Clean | Lift |
|---|---|---|---|
| rim light | 21% | 7% | 2.7x |
| romantic / Romanticism | 36% | 17% | 2.1x |
| stone | 57% | 30% | 1.9x |
| ancient | 57% | 32% | 1.8x |
| solitary / lone | 50% | 32% | 1.5x |
| lantern / lighthouse / tower / monolith | elevated | low | ~2-4.5x |
| figure (a lone person) | 7% | 1% | ~4x |

Higher-risk recipe: **a solitary, ancient stone monument (monolith/archway/lantern/
lighthouse) in dramatic high-contrast 'rim light / chiaroscuro / Romanticism.'**
Likely because (1) lone *figures* echo the human-trigger finding, and (2) a single
dark object in deep shadow more easily collapses toward the uniform-grey block card.

## Secondary finding: gemma was repetitive
Almost every blocked scene was *'A solitary, ancient stone [monolith/archway/lantern]
bathed in ethereal golden-hour light.'* gemma had converged on one template, so the
few slightly-risky motifs recurred constantly.

## Action taken
Added a rotating `SUBJECT_POOL` (oceans, fields, forests, skies, cosmos, gardens,
still life, animals, abstract, weather...) injected into the scene prompt each run,
plus explicit instruction to vary lighting and avoid lone stone monuments / figures.
This diversifies the posters and trims the over-represented triggers. The re-roll
still backstops the residual stochastic blocks.

## The 28 recovered blocked prompts

1. **quote:** I can do all things through Christ who strengthens me.  —  Philippians 4:13
   - scene: A solitary figure stands at the precipice of a towering, mist-shrouded mountain peak, bathed in divine, ethereal light.
   - style: Sublime, Spiritual / God rays breaking through heavy clouds, strong rim lighting / Digital Painting/Cinematic Photography / Romantic Realism
2. **quote:** Your word is a lamp to my feet.  —  Psalm 119:105
   - scene: A solitary, ancient lantern casts a warm, focused beam onto a winding, moss-covered stone path emerging from deep twilight.
   - style: Mystical & Grounded / Chiaroscuro, warm spot-lighting / Digital Painting / Romantic Realism
3. **quote:** Your word is a lamp to my feet.  —  Psalm 119:105
   - scene: A single, ancient lantern casts a warm, focused beam onto a winding, moss-covered stone path disappearing into a deep, atmospheric forest.
   - style: Mystical, Serene / Chiaroscuro, Volumetric / Cinematic Photography / Romantic Realism
4. **quote:** The future belongs to those who believe in their dreams.  —  Eleanor Roosevelt
   - scene: A solitary figure stands on a precipice overlooking a vast, luminous cityscape bathed in dawn light.
   - style: Utopian/Cinematic / Golden Hour/Volumetric / Digital Painting / Hyperrealism
5. **quote:** The Lord is my light and my salvation.  —  Psalm 27:1
   - scene: A solitary, ancient lighthouse stands resolute against a dramatic, stormy sea under a breaking dawn.
   - style: Sublime, epic / High contrast chiaroscuro, golden rim light / Cinematic photograph / Romanticism meets modern realism
6. **quote:** Walk by faith, not by sight.  —  2 Corinthians 5:7
   - scene: A lone, ancient stone archway stands against a vast, soft twilight sky.
   - style: Minimalist, ethereal / Soft ambient glow, low contrast / Digital painting / Cinematic realism
7. **quote:** Do everything in love.  —  1 Corinthians 16:14
   - scene: A vast, tranquil garden bathed in soft, ethereal light, symbolizing unconditional affection.
   - style: Serene, vibrant / Golden hour glow, diffuse / Digital painting / Romanticism
8. **quote:** Truth is the highest thing that man may keep.  —  Geoffrey Chaucer
   - scene: A lone, ancient stone monolith stands bathed in ethereal light against a vast, calm sky.
   - style: Sublime, minimalist / Golden hour, dramatic rim light / Digital painting / Cinematic realism
9. **quote:** Truth is the highest thing that man may keep.  —  Geoffrey Chaucer
   - scene: A solitary, ancient stone archway stands against a vast, luminous celestial expanse.
   - style: Serene, grand / Ethereal glow, deep shadows / Digital painting / Cinematic realism
10. **quote:** Trust in the Lord with all your heart.  —  Proverbs 3:5
   - scene: A vast, silent mountain range bathed in ethereal dawn light.
   - style: Serene, epic / Golden hour, diffused / Digital painting / Cinematic realism
11. **quote:** Love is patient, love is kind.  —  1 Corinthians 13:4
   - scene: A vast, tranquil garden bathed in soft, diffused sunlight.
   - style: Serene, organic / Golden hour, diffused / Digital painting / Romantic realism
12. **quote:** Do everything in love.  —  1 Corinthians 16:14
   - scene: A vast, serene garden bathed in ethereal morning light, symbolizing selfless devotion.
   - style: Ethereal, peaceful / Soft, golden hour / Digital painting / Romanticism
13. **quote:** The Lord is my light and my salvation.  —  Psalm 27:1
   - scene: A solitary, ancient stone spire rises through a serene dawn sky, illuminated by a singular beam of golden light.
   - style: Ethereal, Majestic / Cinematic rim light, soft glow / Digital painting / Romanticism meets minimalism
14. **quote:** I can do all things through Christ who strengthens me.  —  Philippians 4:13
   - scene: A solitary, towering monolith of ancient stone bathed in ethereal morning light, symbolizing unwavering strength.
   - style: Sublime, majestic / Golden hour, volumetric rays / Digital painting / Cinematic fantasy
15. **quote:** I can do all things through Christ who strengthens me.  —  Philippians 4:13
   - scene: A lone, ancient stone archway stands against a vast, luminous sunrise over rolling, misty hills.
   - style: Epic, serene / Golden hour, volumetric rays / Digital painting / Cinematic matte painting
16. **quote:** I can do all things through Christ who strengthens me.  —  Philippians 4:13
   - scene: A lone, resilient tree stands firm against a dramatic, luminous sky.
   - style: Sublime, Serene / Golden hour backlighting / Digital painting / Cinematic fantasy
17. **quote:** The unexamined life is not worth living.  —  Socrates
   - scene: A lone, ancient stone observatory sits on a vast, misty mountain peak under a quiet, luminous sky.
   - style: Minimalist, profound / Soft dawn glow, volumetric / Digital painting / Cinematic matte painting
18. **quote:** Light tomorrow with today.  —  Elizabeth Barrett Browning
   - scene: A solitary, glowing seed resting on damp earth under a soft dawn sky.
   - style: Minimalist, hopeful / Soft golden hour / Digital painting / Cinematic fine art
19. **quote:** The journey of a thousand miles begins with one step.  —  Lao Tzu
   - scene: A single, moss-covered stone rests at the edge of a vast, misty forest path leading into soft light.
   - style: Serene, expansive / Soft morning glow, volumetric light / Digital painting / Cinematic realism
20. **quote:** This is the day the Lord has made.  —  Psalm 118:24
   - scene: A vast, serene mountain landscape bathed in golden morning light.
   - style: Epic, tranquil / Golden hour, volumetric / Digital painting / Cinematic fantasy
21. **quote:** Your word is a lamp to my feet.  —  Psalm 119:105
   - scene: A solitary, ancient stone path illuminated by a singular, ethereal beam of sunlight cutting through dense fog.
   - style: Minimalist, serene / Dramatic volumetric rays, high contrast / Digital painting / Cinematic realism
22. **quote:** Your word is a lamp to my feet.  —  Psalm 119:105
   - scene: A solitary, ancient stone path illuminated by a single, soft beam of moonlight filtering through a dense canopy.
   - style: Ethereal and tranquil / Cinematic rim light, deep shadows / Digital painting / Romantic realism
23. **quote:** Love is patient, love is kind.  —  1 Corinthians 13:4
   - scene: A serene, vast garden scene illustrating gentle endurance.
   - style: Ethereal tranquility / Soft golden hour glow / Digital painting / Romantic realism
24. **quote:** Fall seven times, stand up eight.  —  Japanese Proverb
   - scene: A lone, stylized ancient stone lantern stands resilient against a vast, misty dawn.
   - style: Serene, stoic / Soft volumetric light, early morning / Digital painting / Cinematic realism
25. **quote:** Fall seven times, stand up eight.  —  Japanese Proverb
   - scene: A solitary, ancient stone monolith stands firm against a turbulent, vast sea under an expansive sky.
   - style: Dramatic, enduring / Moody, diffused sunlight breaking through clouds / Digital painting / Cinematic realism
26. **quote:** Fall seven times, stand up eight.  —  Japanese Proverb
   - scene: A solitary, ancient stone lantern stands resilient against a vast, turbulent ocean under a dramatic sky.
   - style: Epic, enduring / Dramatic rim light, overcast / Digital painting / Cinematic realism
27. **quote:** Fall seven times, stand up eight.  —  Japanese Proverb
   - scene: A solitary, ancient stone lantern stands resiliently amidst a misty, rugged shoreline as waves gently roll in.
   - style: Ethereal, stoic / Soft dawn glow, diffused / Digital painting / Cinematic realism
28. **quote:** Be strong and courageous.  —  Joshua 1:9
   - scene: A solitary, monumental rock formation stands against a vast, luminous dawn sky.
   - style: Epic, serene / Golden hour, volumetric / Digital painting / Cinematic fantasy