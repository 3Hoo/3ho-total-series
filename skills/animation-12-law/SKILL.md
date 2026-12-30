---
name: animation-12-law
description: Use when authoring or rewriting AI video/animation prompts from a rough shot draft, or fixing floaty, weightless, evenly interpolated, mushy, or robotic motion.
---

# Animation 12 Laws — Motion Prompt Authoring

Replace dead constant-velocity interpolation with a global six-stage motion spine for character, creature, prop, mascot, or mecha shots:

`stillness -> preparatory action -> sudden acceleration -> large overshoot -> sharp stop -> delayed follow-through`

**Not for:** photoreal live-action (exaggeration reads as artifacts), pure camera moves, or static images.

## Scope & Production Boundary

- **Prompt text only:** Never invoke paid external video APIs without user approval. For separately authorized local execution use [total-comfy](../total-comfy/SKILL.md) with licensed weights.
- **Production & pixel gates:** Actual reference or asset delivery requires [total/SKILL.md](../total/SKILL.md) (rights, approved reference art locked in `SUBJECT`, verification). Never use raw AI video as finished pixel art or game VFX, or bypass [total-pixel](../total/references/pixel.md) and [total-vfx](../total/references/vfx.md) part tables, palette/grid rules, and `.aseprite` raw assets.

## Execution Flow

1. **No interrogation:** Ask only if duration, aspect ratio, or a cited reference sheet is missing; else pick defaults and append a short assumptions block.
2. **One beat per shot:** Use `still -> one-sentence beat -> still` (shot = 3–4× beat), a beat-matched `[MOTION STYLE]` header, locked `SUBJECT`/`BACKGROUND`/`LIGHT`/`TIMING RULE`, constant decoupled `CAMERA RULE`, and `NEGATIVE`.
3. **Dual output:** Always output `[LONG]` and `[SHORT]` and state which to try first.

## References by Need

| Need | Reference |
|---|---|
| 12-principle table, 6-step procedure, `[SHORT]` priority, mistakes & fixes | [video-prompt.md](../../recipes/motion/video-prompt.md) |
| `[MOTION STYLE]` presets (`snappy-comic`, `naturalistic-soft`, `weighty-heavy`) | [presets.md](references/presets.md) |
| Annotated 4-shot `[LONG]`/`[SHORT]` template | [worked-example.md](references/worked-example.md) |
