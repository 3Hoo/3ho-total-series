# `total-retopo`

Universal **Stage 2 Retopology & Optimization** solver package for the `Total` Series 3D pipeline.
Works on arbitrary `.glb` / `.gltf` / `.obj` meshes without any part-specific schema or `asset.json`.

## Process Isolation & Licensing

- **OpenClare (`GPL-3.0-or-later`)** is invoked strictly as an external isolated CLI subprocess (`OPENCLARE_BIN`), never linked in-process.
- **Blender (`GPL-3.0-or-later`)** is invoked strictly headless via `--background --python <temp_script.py>` (`BLENDER_BIN`).

## Static mesh audit

Use [static_audit.py](total_retopo/static_audit.py) to compare approved static props before and after reduction. It runs directly in Blender (tested with 5.2); no OpenClare, model weights or package installation required. Use a separate Blender user environment for batch jobs.

```powershell
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P packages/total-retopo/total_retopo/static_audit.py -- prop.glb report.json
```

Pass a trusted local GLB or Blender file and a **new** report path in an existing directory. The report records the input file SHA-256, current frame and evaluated triangles per mesh object, largest first. Positive `zero_area` or `nonadjacent_pairs` counts call for inspection. The example gives two zero-based evaluated triangle indices. Exit zero means a report was written, not that the asset passed. Correct the source or choose a less aggressive reduction and compare again.

Scope: current view layer, viewport modifier settings, excluding objects hidden from rendering. No instance expansion, inter-object clashes, containment or animation sweep. Exact coincident positions count as shared vertices even across UV seams. The overlap test skips triangles sharing any position and zero-area faces. BVH contacts are numerical candidates, not proof of penetration. Inspect dense high-poly parts separately to bound memory.

## 5 Geometry Profiles

1. `deform_socket`: Deforming character parts (`head`, `body`, `limbs`) with optional `socket_collar` adaptation (`N >= 8` even neck ring, default `16v`) and `--symmetry` timeout fallback.
2. `thin_shell`: Ultra-thin double-walled AI garments, capes, banners, and leaves (`extract_outer_shell` -> OpenClare `organic` -> optional `apply_solidify(..., use_even_offset=False)`).
3. `hard_surface`: Mechanical/automotive props (`OpenClare hard-surface --crease-angle 30`) after hygiene weld/small-shell cleanup.
4. `organic_hybrid`: Organic props or multi-component AI hybrids (`TRELLIS.2`) routed via `OpenClare organic`.
5. `static_lod`: Static environment/architectural background props (`Blender Collapse Decimate`).

## Environment Variables

- `OPENCLARE_BIN`: Path to compiled `openclare` / `openclare.exe` binary (fallback checks `PATH`, `<repo>/.local/openclare/target/release/openclare[.exe]`, and `<repo>/.cache/local/...`).
- `BLENDER_BIN` / `BLENDER_EXE`: Resolved via `total_core.paths.resolve_blender_bin()`.

## Neural Cross-Field & Remote HF Training (`total_retopo.neural`)

- [`total_retopo/neural/features.py`](total_retopo/neural/features.py): Normal-aware kNN graph, 4-RoSy rotation-invariant encoding, and `--cross-field` / `--density` exporters.
- [`total_retopo/neural/model.py`](total_retopo/neural/model.py): `UnifiedRetopoNet` (`lite` and `pro_6000ada` presets, optional DINOv2 projection).
- [`total_retopo/neural/hf_dataset.py`](total_retopo/neural/hf_dataset.py): Commercial-safe license gate (`CC0`, `MIT`, `Apache-2.0`, `BSD-2/3-Clause`) and compact `.npz` shard curation/streaming via `3Ho/total-retopo-cc0-v1`.
- [`total_retopo/neural/train_remote.py`](total_retopo/neural/train_remote.py) & [`README_REMOTE_TRAIN.md`](total_retopo/neural/README_REMOTE_TRAIN.md): Remote RTX 6000 Ada (48GB) `bf16` training loop with HF checkpoint resume/upload (`3Ho/total-retopo-net-v1`).

## Applying the OpenClare `--cross-field` Patch (GPL-3.0 Isolated Build)

To reproduce the `--cross-field <FILE>` input flag inside the isolated `.local/openclare` clone:

```bash
git -C .local/openclare apply <repo>/packages/total-retopo/patches/openclare-crossfield.patch
cargo build --manifest-path .local/openclare/Cargo.toml --release --bin openclare
```

## Current Verification Status (Verified vs. Unverified)

- **Verified**:
  - 3-domain (`organic`, `hard-surface`, `thin-shell`) local PoC (`UnifiedRetopoNet` -> OpenClare `--cross-field` + `--density`), reducing poles and surface error against baseline curvature fields on synthetic/unseen head, beveled hard-surface, and thin-shell cloaks.
  - HuggingFace Hub dataset/checkpoint round-trip (`3Ho/total-retopo-cc0-v1`, `3Ho/total-retopo-net-v1`).
  - Unit tests for `ring_operators.py`, `semantic_strokes.py`, `openclare_bridge.py`, and `total_retopo.neural`.
- **Unverified**:
  - **Facial concentric loops (eye/mouth rings) and articulated joint C/D-loops (knees/elbows/shoulders)** are NOT yet proven end-to-end on real meshes via neural cross-field alone. The local PoC organic corpus covered only 3 base heads with zero full-body/joint meshes, and 4-RoSy cross-field + density guidance alone does not enforce closed concentric rings or explicit 3/5-pole placement without paired `--curves` / `--poles` constraints or explicit ring operators.
