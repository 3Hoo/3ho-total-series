---
name: total-comfy
description: Use bundled ComfyUI workflows for image generation/editing, pixel art, video generation, multiview sheet splitting, image-to-3D, PBR texturing, rigging and etc. Select a workflow from the local catalog, read its input/output contract, and run it via run_workflow.py.
---

# Total Comfy (`total-comfy`)

For linked installs, resolve this SKILL.md to its real path before following relative links. The source repository must be readable.

Use this skill's [workflow catalog](samples.md) to select a tool for the user's task, then read only its `workflows/<name>.md`. Workflow JSON and documentation live together here; do not use `3HO_COMFY_WORKFLOW`.

For asset production, follow [total-board](../total-board/SKILL.md). Reuse the caller's asset and board context; link verified outputs to their workflow and input versions. Skip board work for setup, diagnostics, workflow editing and unrelated one-off runs.

## Call a workflow

Resolve scripts relative to this SKILL.md, not the caller's working directory. In PowerShell:

```powershell
$skill = "skills/total-comfy"
uv run python "$skill/run_workflow.py" image-edit-qwen.json --list-vars
uv run python "$skill/run_workflow.py" image-edit-qwen.json `
  --var "input=./input/source.png" --var "prompt=Change the background to white" `
  --var width=1024 --var height=1024 --var savepath=edits/result `
  --out ./output/edits
```

### CLI and overrides

- Bare filenames select active workflows regardless of cwd, with a deprecated fallback for archived jobs. Explicit paths are also supported.
- UI JSON: `--var Name=Value` targets a SetNode, node title, numeric node ID (no `#`), or supported loader alias. Internal SetNodes are not necessarily user parameters.
- API JSON: `--set NodeID.inputs.Key=Value`. Also works after compiling UI JSON.
- `--list-vars`: graph inspection plus sidecar/embedded notes; does not submit work.
- `--check-nodes`: check the selected graph's compiled node types against live `/object_info` after overrides. No upload or job submission. Missing types or an unavailable schema exit nonzero. This does not validate model files, input availability, rights, or execution.
- `--dump-api <file.json>`: compile/check overrides without submission or image upload. Uses server node schemas when available; offline fallback is not execution validation.
- `--out`: local download directory. Workflow `SavePath` controls server-side naming, not this directory.
### Server and inputs

- Server: `COMFY_URL` or `--url` (default `http://127.0.0.1:8188`); optional `COMFY_TOKEN` (Bearer) or `COMFY_COOKIE` (raw `Cookie` header, e.g. `authservice_session=<value>` for the Kubeflow-proxied server; it expires 24 h after issue, and its base64 value starts with the issue Unix time before `|`. On a `session expired` / HTTP 302/401 error, ask the user for the current value from the browser, not a previously pasted one). Check `/system_stats` and `/object_info` when preparing an execution.
- Optional image slots (a LoadImage feeding only If/Else switches, e.g. `ref_count` gating) whose file is missing on the server are pointed at an uploaded 1×1 placeholder before submission (`PLACEHOLDER <id>`); no dummy file is needed for unused slots.
- Local image files passed via UI LoadImage overrides are uploaded automatically. Meshes and folder inputs must be accessible on the server; no automatic mesh upload.

### 3D routes

Use the [shape route table and examples](samples.md#3d-형상-경로). Choose **one** source per part: VecShape (Mstafa-awad) for a quick single view, TRELLIS.2 (visualbruno) for complex shapes or four consistent views, or direct Blender modeling for precise fits and moving parts. Never require image generation for an existing GLB.

- Check silhouette, thickness, scale and fit first. Fix major shape errors upstream. Only refine visible surface detail: use visualbruno Direct3D-V3 with the aligned GLB and one or four matching views. Save 1024 first. Keep the original if refinement does not improve the game view.
- Use native Direct3D-V3 for compatibility, native Pixal3D with known horizontal FOV for a different coarse estimate, and Hi3D only for separately approved research. Do not use MoGe2 in commercial work or assume that a manual FOV bypasses it in the visualbruno Pixal3D loader.
- Check the selected JSON with `--list-vars` and `--check-nodes`. Verify weights, ABI, rights and alignment separately. Never silently change implementations.
- Use the [shared Windows and Linux uv setup](install.md). Select node folders and model sections separately with `-Only` and preview both with `-DryRun`. Do not sync the full cu128 node bundle on cu130.
- SQuadGen does not supply UVs. UltraTex requires a compatible UV'd mesh; check the selected branch's commercial permissions before running it.

## Execution boundaries

Proceed with requested local work within the calling pipeline's review policy. Do not add a separate approval step. Ask only about ambiguous required inputs or consequential choices.
Missing documentation alone is not a blocker if the contract is clear from the graph; never guess ambiguous semantics.

Check graph wiring and selected branch dependencies. For IMAGE/MASK pairs from one LoadImage, set the main image to an RGBA PNG, not the mask variable.
After execution verify expected files, inspect images, and validate meshes/textures before handoff. `RESULT_PATH` can be server-side only; it is not proof of a local download.

## Maintain the catalog

```powershell
uv run python "$skill/describe_workflow.py"                 # all bundled workflows
uv run python "$skill/describe_workflow.py" image-edit-qwen.json  # one workflow
uv run python "$skill/test_run_workflow.py"
uv run python "$skill/test_describe_workflow.py"
```

Keep sidecars handwritten. Use `--list-vars` for the current graph interface.
Review the handwritten contract when the graph changes.
See [authoring notes](references/workflow-spec-template.md). Do not treat a generated stub as a verified contract.
