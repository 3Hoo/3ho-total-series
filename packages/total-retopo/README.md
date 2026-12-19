# `total-retopo`

Universal **Stage 2 Retopology & Optimization** solver package for the `Total` Series 3D pipeline.
Works on arbitrary `.glb` / `.gltf` / `.obj` meshes without any part-specific schema or `asset.json`.

## Process Isolation & Licensing

- **OpenClare (`GPL-3.0-or-later`)** is invoked strictly as an external isolated CLI subprocess (`OPENCLARE_BIN`), never linked in-process.
- **Blender (`GPL-3.0-or-later`)** is invoked strictly headless via `--background --python <temp_script.py>` (`BLENDER_BIN`).

## 5 Geometry Profiles

1. `deform_socket`: Deforming character parts (`head`, `body`, `limbs`) with optional `socket_collar` adaptation (`N >= 8` even neck ring, default `16v`) and `--symmetry` timeout fallback.
2. `thin_shell`: Ultra-thin double-walled AI garments, capes, banners, and leaves (`extract_outer_shell` -> OpenClare `organic` -> optional `apply_solidify(..., use_even_offset=False)`).
3. `hard_surface`: Mechanical/automotive props (`OpenClare hard-surface --crease-angle 30`) after hygiene weld/small-shell cleanup.
4. `organic_hybrid`: Organic props or multi-component AI hybrids (`TRELLIS.2`) routed via `OpenClare organic`.
5. `static_lod`: Static environment/architectural background props (`Blender Collapse Decimate`).

## Environment Variables

- `OPENCLARE_BIN`: Path to compiled `openclare` / `openclare.exe` binary (fallback checks `PATH`, `<repo>/.local/openclare/target/release/openclare[.exe]`, and `<repo>/.cache/local/...`).
- `BLENDER_BIN` / `BLENDER_EXE`: Resolved via `total_core.paths.resolve_blender_bin()`.
