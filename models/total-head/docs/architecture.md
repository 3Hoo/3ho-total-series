# TotalHead Architecture & Ecosystem Contract

## 1. Modular Character Pipeline (StdGEN-Inspired)
```
Single Concept Portrait (with hair / outfit / accessories)
   ├──► TotalHead  ──► Canonical Quad Head + Separated Eyes/Brows + Facial Shape Keys
   ├──► HairDeck   ──► Separated Hair Strands / Strips aligned to TotalHead cranium
   └──► TotalCloth ──► Separated Outfit Shells aligned to Body/Neck socket
```
All modules share the canonical Blender frame (`+Z` up, `-Y` front, `+X` anatomical left) and normalized unit bounding box (`center`, `scale`), enabling deterministic part composition without re-meshing.

## 2. Clean License & Data Strategy
- **Reference only:** `third_party/StdGEN` (`Apache-2.0` code) for canonical rendering and semantic-layer decomposition design. No restricted StdGEN checkpoints or non-commercial academic datasets are used in training.
- **Stage 1 Pretraining Corpus (Large-Scale):**
  - `ICT-FaceKit Light` (`MIT`): 400 sampled identities × exact 53 ARKit blendshape subset + vertex landmark indices.
  - `Broadside 2037` (`CC0-1.0`): up to 300 verified CC0 VRMs with **hair-on portrait renders** as inputs and **hair/cloth-stripped bare head + cleaned finite morphs** as targets.
- **Stage 2 Master Archetypes & LoRA / Held-Out Eval:**
  - `anime_akane` (`CC0-1.0`): 3,257-quad face + separated multi-layer eyes (`Eye.L`, `Eye.R`) + verified blinks/gaze/mouth morphs.
  - `ict_globe` (`MIT`) / `Vitruvian` (`CC0-1.0`): quad face with orbital eye sockets + separated 3D eyeballs.
  - Strictly held-out zero-shot tests: `amarillo-blender-chan` (`CC0`), `rain-v4` (`CC-BY-4.0`), 20 held-out Broadside VRMs, 20 held-out ICT identities.
  - Western style LoRA adaptation: Blender Studio `CC-BY-4.0` (`ellie`, `rex`, `victoria`, `phil`, `jay`, `spring`), tested on held-out `rain-v4`.
