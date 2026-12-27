---
name: blender-ucupaint-texturing
description: Layer-based PBR texturing in Blender with the Ucupaint extension, run as an agent-draft → human feedback/edit → repeat loop. Reads Ucupaint's operators and data model from the installed version at runtime instead of hardcoding them, so Ucupaint/Blender updates are followed. Runs on top of blender-skills (blender-core execution, UV, baking, PBR rules, QA, export). Use for texturing game assets in Blender without Substance Painter, or any Ucupaint layer/mask/bake task.
---

# Ucupaint Texturing (agent + human loop)

## Runs with blender-skills (required)
This skill only drives Ucupaint. Everything else comes from `$env:AGENT_SKILLS_DIR/blender-skills/`:

| Step | Skill |
|---|---|
| Executing bpy (MCP live / headless), context and enum rules | `blender-core` — read it first |
| Mesh check before any bake | `blender-asset-qa` (`qa_check.py`) |
| UVs (non-overlapping, padding) | `blender-retopology-uv` |
| High→low normal/AO from a separate high poly | `blender-texture-baking` (or Ucupaint bake type `OTHER_OBJECT_NORMAL`) |
| Value ranges, color spaces, ORM packing, engine conventions | `blender-pbr-materials` |
| Review renders | `scripts/yp_review.py` (EEVEE). `blender-asset-qa` `review_shots.py` is Workbench and can't show procedural layers |
| Engine export | `blender-export-pipelines` |

Scripts follow the blender-skills contract (`run(**kw) -> dict`, CLI prints `@@JSON@@`) and import `blender-core/scripts/_bpyx.py`.

## Never call Ucupaint from memory
Operator names, arguments and enum values change between versions (3.0 renamed Vector→Mapping and split Bump into a Height channel). Every session:
1. `yp_describe.py` → env (Blender + Ucupaint versions), `{operator: description}`, `api_diff` against `references/api-snapshot.json`.
2. `api_diff` not empty → read the release notes (https://github.com/ucupumar/ucupaint/releases) for what changed, adjust, then `--update-snapshot`. Never update the snapshot without reading the diff.
3. Before each call: `yp_describe.py -- --ops 'y_bake_to_layer'` for exact props, defaults, enum ids and `needs_ctx`. `ENUM(dynamic)` = items depend on the scene; pass a value and read the error.
   `needs_ctx` = context members the operator reads that only Ucupaint's panels provide (`parent`, `layer`, `mask`, `modifier`...). Pass them as data paths: `--ctx '{"layer":"yp.layers[2]","mask":"yp.layers[2].masks[0]"}'` (`yp.` = Ucupaint node tree, otherwise window manager, e.g. `ypui.layer_ui`). Some listed members are optional (read via `hasattr`); pass them when poll fails.
4. `--types` shows the data model (`YPaint`, `YLayer`, `YLayerMask`, `YBakeTarget`, ...).

## Call
```
python ../blender-skills/blender-core/scripts/run_in_blender.py --blend f.blend scripts/yp_call.py -- \
   --object SM_Crate --op y_new_layer --args '{"name":"EdgeWear","type":"COLOR"}' --out //texturing/iter_02.json --save f.blend
```
Live (MCP): `sys.path.insert(0, r"<skills>/blender-ucupaint-texturing/scripts"); import yp_call; print(yp_call.run(object="SM_Crate", op="y_new_layer", args={...}))`.
- No `--op` = dump only. The dump is the material's Ucupaint stack, non-default values only.
- Structure changes (add/remove/move layers, masks, channels, bakes) → always Ucupaint operators; it rebuilds its node trees.
- Value tweaks → set yp RNA props on `node.node_tree.yp...`, the layer source shown in the dump as `source_node {tree, node, values}` (`bpy.data.node_groups[tree].nodes[node]`), or a ramp shown as `{tree, node, ramp}`. Channel base values = the Ucupaint node's inputs (`base_values` in the dump).
- Bake/new ops act on the **active layer** (`yp.active_layer_index`); new layers are inserted above it.
- Raw `bpy.ops.*.y_*` calls must set the same context `yp_call` sets (`_yp.focus`, `_yp.sync_ui`, `_yp.view3d_override`).

## Collaboration loop
1. **Draft**: build the stack with layer names that state intent (`EdgeWear`, `Grime_AO`, `Base_PaintedMetal`). Write `--out //texturing/iter_NN.json`, render review shots, and report one line per layer.
2. **Human**: edits in the Ucupaint panel, paints masks, or gives feedback (text, screenshot, marked region).
3. **Next iteration**: dump the stack and diff it against your last `iter_NN.json` first. Layers that changed or appeared without you are **human-owned**: do not modify or remove them unless asked. Then apply the feedback and write the next iteration.
4. **Final**: bake targets → save images → `blender-pbr-materials` checks (sRGB BaseColor, Non-Color data, value ranges, ORM) → export.
Live sessions are the user's work (blender-core rule): save a copy before destructive steps.

## Start from existing work (user-provided)
Ucupaint ships no smart materials (its `lib*.blend` hold only internal node groups). Reuse comes from the user: a previous result or a library `.blend`, or a PBR image material. Run `yp_describe.py -- --ops` on these operators before calling them:
- **Layer stack from another Ucupaint material** → `y_open_layers_from_material` (`mat_name`, `asset_library_path`). It adds the layers to the active Ucupaint node.
  - Material in the current file: `mat_name` only.
  - Material marked as an asset in a `.blend`: also set `asset_library_path` to that file (it loads with `assets_only=True`).
  - Plain `.blend` material (not an asset): append it first (`bpy.data.libraries.load(path, link=False)`), then use `mat_name`.
- **PBR image set** (e.g. a downloaded material) → `y_open_images_from_material_as_single_layer`: one layer with an image per channel.
- **Single layers** → `y_copy_layer` / `y_paste_layer`.
- Masks baked from mesh maps (AO, Curvature, Dust...) belong to the source mesh. Rebake them on the new mesh (overwrite in place, see Verified behavior, or `y_rebake_baked_images`). Procedural layers and masks carry over as-is. Unverified on a different mesh.
- Ask the user which source to start from. Don't create or curate a library unless asked.

## Setup / update
- Install (or upgrade) from extensions.blender.org: `blender --command extension install --sync --enable blender_org.ucupaint`.
- If that fails with `CERTIFICATE_VERIFY_FAILED` (corporate proxy), download through the OS certificate store and install the file:
  ```powershell
  $e=(Invoke-RestMethod 'https://extensions.blender.org/api/v1/extensions/?blender_version=5.2.2&platform=windows-x64').data | ? id -eq ucupaint
  Invoke-WebRequest $e.archive_url -OutFile "$env:TEMP\ucupaint.zip"   # verify against $e.archive_hash (sha256)
  blender --command extension install-file -r user_default --enable "$env:TEMP\ucupaint.zip"
  ```
- The same API call shows `$e.version`, the latest release. After any Blender or Ucupaint update, run `yp_describe.py` and handle `api_diff`.

## Verified behavior (Blender 5.2.2 + Ucupaint 3.0.1, 2026-11-02)
- Headless with `--factory-startup` works: the scripts enable Ucupaint themselves.
- Ucupaint's bake operators read `context.space_data` and crash when it is None (MCP timers, headless). `yp_call` borrows a VIEW_3D area. Background Blender with a loaded .blend has one window.
- Ucupaint targets the active object → its active material → that material's active node.
- Bake `bake_device` defaults to `CPU`. Pass `GPU` when available.
- Bake resolution: pass `width`/`height`. `image_resolution` is applied only in the operator's UI invoke, so it is ignored when called from Python (gives 1024).
- Rebake an existing mask/layer in place: `overwrite_current=True, overwrite_name=<entity>, overwrite_image_name=<image>` (keeps its modifiers).
- **Operators can return FINISHED after an internal error** (Ucupaint catches and prints `EXCEPTIION:`/`Error:`). Check stdout and verify the result (image size, dump), not only `result`.
- Never pin `object`/`selected_objects` in a context override: bakes swap selection to temp mesh copies, and a pinned original (hidden for render) fails with "not enabled for rendering".
- Some operators index the UI mirror `wm.ypui` (filled only while Ucupaint's panel draws); `yp_call` runs Ucupaint's `ui.update_yp_ui` first.
- Saving the .blend packs baked images automatically.
- MCP window/area screenshots can come back black; use `yp_review.py` for visual checks.
- Mask value ranges (Suzanne test): Dust 0..0.5 (median ~0), Curvature 0.5 = flat, AO ~1 on open surfaces. Inspect a baked mask's percentiles before choosing ramp stops.
- `y_bake_all_targets` (`necessary_only=True` by default) saved only `M_Box Color.png` for a stack with color layers only. Channels without layers produce no image.
- Unverified: normal map green-channel convention of Ucupaint bake targets. Check `--types` `YBakeTarget` props. Otherwise flip G for Unreal at export (`blender-pbr-materials`).
