# C-Raw (PartCrafter H100) ↔ Evaluator Alignment Specification

- **Status:** Aligned with Astra (`herdr` pane `wZ:pC`, `gpt-6.2-astra`) on `2026-12-11`
- **Reference Artifacts from Evaluator:**
  - [split_snapshot.json](../../runs/evaluator_alignment_v1/split_snapshot.json) — exact non-train exclusion snapshot (`833` declared non-train rows across `10` manifests + `paired_native_inventory` + `ar_v2_all_nontrain_topology_ids`)
  - [stage1_result.schema.json](../../runs/evaluator_alignment_v1/stage1_result.schema.json) — `craw.stage1.v1` JSON schema for Stage-1 multi-part GLB evaluation

---

## 1. Zero-Leakage Training Exclusion Gate (`train ∩ Excluded = ∅`)

1. **Calibration Family (`studio-sprite-fright`, EXCLUDE ALL):**
   - `ellie-v1`, `jay-v1`, `phil-v1`, `rex-v1`, `victoria-v1` and all derived variants (`studio_ellie`, `studio_jay`, `studio_phil`, `studio_rex`, `studio_victoria`), regardless of any legacy `lora_train` tag.
2. **External Evaluation Holdouts (`EXCLUDE ALL`):**
   - `amarillo-blender-chan` / `heldout_amarillo`
   - `rain-v4` / `heldout_rain`
   - `snow-v2` / `heldout_snow`
   - `ef8c34a9399c4d9fb484b297c00c1ba1` (`anthro_raccoon`)
   - Qualitative-only prompt reference (NOT in train, NOT in blind test): `Tatsumaki` bald & concept variants
3. **Existing Non-Train Rows Across All 10 Manifests (`split_snapshot.json`):**
   - All `833` non-train rows (`val: 436`, `test: 383`, `held_out_eval: 12`, `held_out_test: 2`) expanded to original UID, `source_sha256`, and base family/topology ID (including all `74` non-train `topology_id`s in `ar_corpus_v2`, `studio_spring`, `studio_sprite`, `cc0_akane_lod`, `cc0_vitruvian_lod`, `mpfb2_base`, `ict_lod_clean`, etc.).
   - **Rule:** Never train on `ar_corpus_v2.split == "train"` rows naively (`1,220 / 1,481` train rows share a `topology_id` with non-train rows). Only base families whose entire lineage is clean and outside `Excluded` may enter H100 `train` or `val`.
   - Broad origin buckets (`family=blender_studio`, 8-char truncated UIDs) are NOT valid family keys; unresolved lineage -> quarantine (`excluded`).

---

## 2. Stage-1 Multi-Part GLB → Evaluator Interface (`craw.stage1.v1`)

- **Fixed Semantic Part Slots (DO NOT permute/shuffle at train or eval time):**
  - `slot 0`: `Skin` -> `part_00.glb` (required)
  - `slot 1`: `Eye_L` (character's anatomical left, `+X` in Blender /glTF-mapped `+X`) -> `part_01.glb` (required)
  - `slot 2`: `Eye_R` (character's anatomical right, `-X` in Blender) -> `part_02.glb` (required)
  - `slot 3`: `Eyebrow_Eyelash` -> `part_03.glb` (optional if source lacks, must match ground-truth contract)
  - `slot 4`: `Oral` -> `part_04.glb` (NEVER fabricate with empty or dummy meshes)
  - Multiple disconnected islands within the same slot (e.g., separated L/R brow islands in `part_03.glb`, curved/layered anime eye cards in `part_01/02`) are valid. No Hungarian / optimal slot permutation at eval: L/R eye swap = immediate `fail`.
- **Coordinate System & Alignment Policy (`fixed_no_fit`):**
  - Export all 5 GLBs in **shared standard glTF Y-up meters** (`+Y` up, `+Z` front, `+X` anatomical left), such that node-applied conversion `(x, -z, y)` yields exact Blender evaluator frame (`+Z` up, `-Y` front, `+X` anatomical left) matching `p_m = center_m + scale_m * p_canonical`.
  - **Forbidden:** per-part normalization, re-centering via predicted bboxes, or GT-assisted ICP/scale fitting at evaluation time.
- **Metrics & Scope (AC-01 / AC-02 neutral geometry + structure only):**
  - Views: evaluated at exact GT `width_px`, `height_px`, `projection_gl`, and row-major `camera_to_blender_m` (`-Z` view, `+Y` up) -> `head_silhouette_iou` (head without hair).
  - Part geometry: area-weighted surface sampling -> two-way triangle nearest distance `max(P95_{pred->gt}, P95_{gt->pred}) / D_m`, where `D_m` = GT neutral Skin crown-to-chin height.
  - Mesh hygiene & structural gates: `nonmanifold_edges`, `unexpected_boundary_loops`, `degenerate_faces`, `unexpected_intersections` (distinguished from allowed orbital/oral nesting), `rear_cranium`, `hair_contamination`. Missing calibration/GT/rear evidence -> `null` / `unscored` (never pass when required checks are `unscored`).

---

## 3. Dataset Curation & Rejection Rules

- **Allowed Licenses Only:** Exact verified SPDX/source license (`CC0-1.0`, `CC-BY-4.0`, `MIT`) with documented author, source URL, and third-party IP check. Short strings (`"by"`, `"CC_BY"`) or legacy `"curated/passed"` flags alone without verified provenance are quarantined.
- **Exclude from 5-Slot Training:**
  - Missing `Skin`, `Eye_L`, or `Eye_R` semantic labels;
  - Painted-on eyes baked only in skin texture without independent eye geometry;
  - Open rear cranium (hollow/missing back skull);
  - Hair or clothing fused inseparably into `Skin`;
  - Duplicate outer skin shells, degenerate faces, unintended triangle self/inter-part intersections, ambiguous coordinate frame or L/R orientation;
  - Never synthesize missing `Oral` (or missing brows) with dummy geometry.
- **Allowed Clean Anatomy (Do NOT False-Reject):**
  - Separate curved/planar/multi-layer `anime_sheet` eyes (`Eye_L`, `Eye_R`);
  - Intentional eye/mouth openings and neck cut boundary loop on `Skin` (non-watertight is expected and valid);
  - Separated left/right eyebrow/eyelash islands inside `slot 3`;
  - VRoid CC0 assets that pass full 360° cranium + semantic separation checks (do NOT blanket-reject by `"vroid"` name alone, though VRoid beta masks lacking rear skull ARE rejected by the rear-cranium check);
  - High bbox overlap between orbital sockets/`Skin` and `Eye_L/R` or `Oral` (reject fixed bbox-IoU cutoffs; distinguish allowed nesting from unintended triangle intersection).
- **Training Pipeline Contract:**
  - Explicit family-grouped train/val manifests (`shuffle_parts = false`, NO random list slicing for train/val, NO random shuffling of parts across semantic slots).
  - Report verified bundle size as **independent leak-free families / complete 5-slot assets / breakdown by eye structure (`anime_sheet` vs `stylized_globe`)**, not raw view/GLB multiplier count.
