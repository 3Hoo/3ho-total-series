# Bundled workflow validation

This records observed checks, not a permanent server readiness guarantee.

## Single-image shape selection

[The Kandinsky3D graph](../workflows/3d-gen-kandinsky3d.md) ran on Windows cu130 with the official DINOv3 ViT-H/16+ encoder. On the Corsair skull, the 800×880 RGBA input produced the same conditioning pixels as a manually padded 880² cutout. Server time was 190.25 s (seed 51603, INT8, disk, 32,768 tokens). The [profile solver](../../total-3d/modules/highpoly.md#profile-fit) improved the input-view IoU from 95.98% to 98.97%. Blender reopened 599,726 triangles without detected nonadjacent contacts. Six components remained; this is not proof of attachment or a delivery pass.

For the same sculpt rendered frontally and at 40°, the oblique input gave 82.12% vs 58.09% mean IoU on six shared held-out views after symmetry alignment. This does not establish a universal angle. On [Nacre](../../../docs/dev/total-series-roadmap/tasks/T21.md), matching width and refining translation and rotation only, TRELLIS.2 visualbruno had lower mean sampled surface distance (1.74 vs 2.42 mm). Keep it for comparisons. Pixal3D and VecShape timings below refer to [archived graphs](../workflows/deprecated/README.md).

## CUDA 13 runtime

[Isolated setup](../install.md#1-공식-comfyui-설치) checks out [ComfyUI 0.48.0](https://github.com/Comfy-Org/ComfyUI/tree/e9046258e6b3b08f4b22e7b1cd6c99dca31b6d69). Windows and Ubuntu 22.04 on WSL2 used the **same physical RTX 5070 Ti 16 GB**, driver 610.88. Python 3.13 and comfy-kitchen 0.2.43 reported the CUDA backend enabled on both. The isolated bootstrap was tested from Git; the six timed cu130 runs used separate environments with a source archive of that same commit and the same Torch pins. No remote Linux container, RTX 3090 or end-to-end deployment was tested here.

| Nacre, one server execution in seconds | Windows cu128, Torch 2.8 | Windows cu130, Torch 2.10 | WSL2 cu130, Torch 2.11 |
|---|---:|---:|---:|
| Native Direct3D-V3 1.1, 512 → 1024 | 336.689 | 151.125 | 216.471 |
| Native Pixal3D, 1024 | 113.807 | 62.987 | 143.367 |
| VecShape INT8, 512 | 72.148 | 83.455 | 109.136 |

- The two cu130 servers ran byte-identical API graphs per row, sequentially. Each returned a GLB. Timings include server-side loading, not environment setup. These are single observations, not speed guarantees or an isolated test of CUDA versions.
- [Nacre](../../../docs/dev/total-series-roadmap/tasks/T21.md) uses a first-party 768² RGBA render and seed 177. Pixal3D used a manual 5° FOV instead of MoGe2. Direct3D used the same repaired TRELLIS.2 input (30,716 triangles), 12 steps per stage and no 1536 pass. VecShape used CPU marching cubes, with Sage decoder attention on cu128 and SDPA on cu130.
- Faster did not mean closed surfaces. Raw Direct3D boundary edges by index: 5,911 / 3,460 / 3,958 in table order; Pixal3D: 45,683 / 45,491 / 47,102; VecShape: zero for all three. These are not through-hole counts. Compare silhouettes and repair topology before handing off a mesh.
- Windows optional extensions were checked in a separate Git checkout. New visualbruno single- and four-view workflows for TRELLIS.2 and Direct3D-V3 compiled against the live schemas. Schema checks do not establish inference or working multiview alignment.
- Windows cu130, same Nacre coarse mesh and seed, 1024 single view: visualbruno Direct3D-V3 1.1 (`e83a652b`, 15 steps/stage, `target_faces=0`, local BF16 DINOv3 encoder) completed in 206.177 s, with zero boundary and multi-face edges by index. Hi3D (`15389b88`, model swap, Heun 25 steps) completed in 325.065 s with zero boundary and 380 multi-face edges. The native baseline used different sampling and output processing. The [extension recipe](uv-3d.md) is not a tested Linux wheel set.
- Windows cu130 TRELLIS.2 visualbruno single view, CuMesh hole filling and quad reconstruction on: 274.864 s for 6,741,938 triangles. The upstream simplifier also ran as an output node (time included), but its result was not exported. The output retained 124,777 boundary and 81 multi-face edges, unchanged by exact position welding. The sampler settings and post-processing both differ from the cu128 raw run. Do not infer a CUDA-only speedup or assume the result is closed.

## Completed checks

- Local ComfyUI `/system_stats` and `/object_info` reachable; 2,342 node types advertised.
- All 7 bundled JSON files compiled/loaded as API prompts with live node schemas. No missing compiled node types.
- Root and subgraph SetNode/GetNode inspection found no orphan GetNodes.
- Graph-selected model filename enum values were advertised by the server except the SDXL example checkpoint. This does not test file integrity, internal model dependencies or loading.
- `test_run_workflow.py`: OK (fake server submission, overrides, auth, polling, download and error reporting).
- Sidecar scaffolding and cwd-independent workflow lookup are covered by `test_describe_workflow.py`.

## Live execution

`image-split-multiview-2x2.json`: ran from an unrelated temporary cwd, uploaded a synthetic 2048×2048 four-color sheet, executed and downloaded 4 PNGs. Each was 1024×1024. Visual inspection confirmed front=red, left=green, back=blue, right=yellow.

## Constraints discovered

| Workflow | Finding |
|---|---|
| txt2img_sdxl | `sd_xl_base_1.0.safetensors` absent from current checkpoint choices; install or explicitly select a compatible checkpoint |
| Highpoly / Highpoly-Multiview | `seed` SetNode has no GetNode consumers; not a reliable generation seed control |
| Highpoly / Highpoly-Multiview | WTiVo ships Windows binaries only: on a Linux server validation fails (`wtivo_core` / `cppmodules` missing). The class still registers, so Linux servers pass validation and skip it with `PostProcess=fillholes` |
| `3d-rig-skintokens` | Generated on the Linux server (RTX 3090) from a 66k-triangle GLB: a skinned GLB with 29 joints. The history names the file by its `/view` address, which `--out` reads. Joint placement and deformation were not judged |
| `3d-texture-ultratex` | Runner flattens output filenames, so same-basename intermediate views can overwrite each other locally; reuse server view folders |

These adoption checks did not test model generation, mesh quality, rig export, model licenses or paid API execution.

## Model-specific catalog

ComfyUI 0.47.1 (Windows): opened all 17 model-specific workflows in the browser plus the Qwen edit and P-H3 image-generation subgraphs. Rendered node bounds had no overlaps or nodes outside their groups; the browser and runner emitted the same node-to-node links. Top-level cables stay within their groups; shared inputs and outputs use named Set/Get links across groups. The layout check was independent of inference and package installation.

The actual ComfyUI validator accepted 20 prompt cases, including both video modes, optional image reference counts, and same-server `MeshPath=… [output]`. The two Direct3D-V3 node classes were loaded separately from the pinned release for validation, not installed into the live server. VecShape and Direct3D-V3 canvases were rendered with the released node schemas because those packs were absent from the live server. No generation jobs were queued. `test_model_workflow_graphs.py` covers group wiring, prompt contracts and save nodes without a server.

## Linux server generation runs

ComfyUI 0.49.0 (Linux), RTX 3090 24 GB, Torch 2.8.0+cu128, jobs sent through `run_workflow.py`. "Ran" means the job ended without an error and its files were downloaded; the note says what was looked at.

| Workflow | Result |
|---|---|
| `image-edit-qwen` | Ran with 0 and 1 references and the prompt refiner on; the refiner alone can take about 5–10 minutes |
| `image-edit-ph3`, `ref-to-image-moss-snapref`, `text-to-image-krea2`, `text-to-image-moss`, `pixel-art-moss`, `image-split-multiview-2x2` | Ran |
| `3d-gen-trellis2` / `-mv`, `3d-gen-pixal3d-mv` | Ran; full shapes from rendered-style pictures (530 s / 1084 s / 198 s). `3d-gen-trellis2` gives a flat slab for a cartoon illustration, see its contract |
| `3d-gen-vecshape` | Ran; surface quality not judged |
| `3d-refine-hi3d` | Ran on a same-server result named `… [output]`; shape kept |
| `3d-texture-ultratex` | Ran on a rough 66k-triangle mesh; texture quality not judged |
| `3d-retopo-squadgen` | Ran on upstream `blockLP.ply`: 1,344 quads. A rough 66k-triangle character mesh failed in QuadExtraction |
| `3d-rig-skintokens` | Ran, see the table above |
| `video-gen-minimaxh3`, `video-postprocess` | Ran; frames look right |
| `3d-refine-direct3d-v3-mv` | **Stopped the server** at the first step of the `1536` stage: `CUDA error: invalid argument`, process aborted. [ComfyUI #18517](https://github.com/Comfy-Org/ComfyUI/issues/18517) reports the same error for Krea2 and works around it with `--disable-comfy-compiler`. With that flag and another mesh (the `3d-gen-trellis2-mv` result of the same four views) it finished in about 40 minutes, 25 of them in the `1536` stage; shape kept, face details sharper. The stopped mesh was not run again with four views |
| `3d-refine-direct3d-v3` | With `--disable-comfy-compiler`, a bust mesh ran out of GPU memory in the `1536` stage; the server kept running. No finished run here |
| `3d-gen-pixal3d` (as bundled), `3d-animate-mocapanything` | Not run |
| `3d-hair-hairdeck` | Not run: its `sam3` and `dinov3` models are not installed there |

A job waits in the server's queue inside `--timeout` (600 s by default), so raise it for 3D jobs.

## Direct3D-V3 1.1 on Windows

ComfyUI core (`master ≥ 6e6edc661`, `comfy-kitchen ≥ 0.2.43`, `comfy-aimdo ≥ 0.6.2`) natively runs Direct3D-V3 1.1 across all three stages (`512 → 1024 → 1536`) using `Comfy-Org/Direct3D-v3` single-file INT8 weights (`direct3d_v3_1.1_{512,1024,1536}_int8_convrot.safetensors`) and ungated `dino_v3_vit_h_bf16.safetensors` (no `HF_TOKEN` required).

Verified end-to-end on Windows with an RTX 5070 Ti (16 GB VRAM), 32 GB RAM, and Torch 2.8.0+cu128 (`--disable-fast-disk --cache-none` with DynamicVRAM ModelMMAP enabled). The four-view `512` (12 steps) → `1024` (12 steps) → `1536` (10 steps) `euler`/`simple` (`cfg=4.0`) cascade refined a `CuMesh` DC-Quad bare-head mesh (2.97M verts / 5.90M faces) across four RGBA views (`InvertMask` foreground masks) into a 7.68M-vert / 15.36M-face GLB without OOM, eliminating both single-view `Hi3DRefine`'s back-of-neck seam step and single-stage `1024` refinement's occipital voxel-band clipping.

### VecShape on Windows

The extracted PixelArtistry 01 VecShape branch completed with a pinned INT8 conversion recipe and actual Sage decoder calls (reproducible locally from `wushuang98/VecShape` rev `91ce3b055dd3564e5db9f519e5a63195ce640050` via [install_vecshape_int8.ps1](../install_vecshape_int8.ps1), though normal setup downloads the byte-identical checkpoint directly). On the tested Windows runtime, the INT8 sampler failed when moving the DiT back to CPU; GPU retention in sampling and decoding allowed GLB export without changing generation settings. On the clean-alpha reference with seed 177, the INT8 and original-weight runs received identical conditioning pixels; the level-front and level-side silhouette overlaps were 99.66% and 99.36%, respectively.

### Legacy custom-node `fillhole_cpp`

The optional `fillhole_cpp` build for the legacy standalone `ComfyUI-Direct3D-V3` custom-node `.runtime` (via [install_direct3d_fillhole.ps1](../install_direct3d_fillhole.ps1) with [direct3d-fillhole-windows.patch](direct3d-fillhole-windows.patch); requires Windows x64, Python 3.12, PyTorch 2.8.0+cu128, CUDA Toolkit 12.8, and VS 2022 MSVC 14.38) preserved triangle indices on three synthetic boundary loops compared with the upstream kernel's single launch. Applying the same fill function to saved Direct3D-V3 GLBs reduced open edges (12,474 → 36 on an aligned bust; 40,185 → 3 on a pinecone) without changing vertex coordinates. Blender still showed surface defects; the lower edge count is not a quality guarantee.

## SkinTokens on Windows

- Runtime validation: Python 3.12.10, NumPy **2.3.2 and 2.5.4**, Torch 2.8.0+cu128, RTX 5070 Ti. Blender 5.2.1 / Python 3.13.13 used an isolated dependency target with NumPy 2.5.4.
- Wolfman model loading, inference, voxel postprocessing, weight transfer, UE5-name conversion and GLB export completed. All 2,512 vertices had finite normalized weights and valid joint indices; weight sums were 0.99999988–1.00000012. The 2.3.2 run took about 70 seconds including loading.
- **Only 7 bones were predicted. Runtime compatibility passed; production rig quality did not.** Other meshes, all NumPy 2 releases, embedded bpy and Linux were not validated. The 2.3.2 test used an import overlay rather than changing the shared environment.
- Shared NumPy 2.3.2 satisfies the inspected llama-cpp-python (<=2.3.2), numba (<2.5) and rembg (>=2.3) constraints. This does not resolve unrelated protobuf conflicts.
- Windows setup is declared in `nodes.txt`; `install_nodes.ps1` has no node-name-specific behavior. Regression checks: `uv run python <skill>/test_install_nodes.py` (temporary Git repositories and mocked package installation).

### Managed patch maintenance

`install_skintokens.py` generates a requirements copy and applies an idempotent patch to the pinned node's `nodes.py`. Both headless server and bone-renaming launches use factory settings, a nonzero Python-error exit code and the dependency bootstrap. Unexpected upstream code/requirements abort before package installation; review the patch before changing the node pin.

The node's Git directory contains `install_nodes_skintokens/`: generated requirements, `blender_bootstrap.py`, `blender-deps/`, and the original `nodes.py.before-install` backup. The recipe preserves existing Torch/attention and does not run upstream optional bpy/FlashAttention installation. Blender dependency pins: bottle 0.13.4, dill 0.4.1, NumPy 2.5.4, SciPy 1.18.1, trimesh 5.2.0, tornado 6.6.1. `SKINTOKENS_BLENDER_PATH` is honored for both launches.

## Retopology (SQuadGen)

Observed 2026-11-11 on Windows 11, RTX 3050 8 GB (1–3 GB already used by the desktop), local ComfyUI v0.42.0, torch 2.8.0+cu128; SQuadGen runtime torch 2.9.1+cu128, SQuadGen `b00a83b`, QuadTools `79690de`.

### Completed checks

- `install_squadgen.py` on Windows: venv, pinned torch, MSVC build of QuadTools, final import and torch-build assert all passed.
- Runner alone (`squadgen_run.py`, no ComfyUI) on upstream `examples/test_data/blockLP.ply` (4,072 triangles), `resolution=4096 mix_precision=true`: quad mesh extracted. `subdivisions` 0 / 1 / 2 / 3 gave 75 / 300 / 1,200 / 4,800 quads. Loop simplicity FratioN 0.89, EratioN 0.92; closed mesh, genus 3.
- Blender 5.2.2 import of the quad PLY: 4,800 faces, every face a quad, same bounding box as the input.
- GLB input: `_normalize_mesh` welded 1,966 GLB vertices to 505. A PLY made from a GLB matched the GLB in Blender only with `forward_axis="NEGATIVE_Z", up_axis="Y"`.
- `3d-retopo-squadgen.json` through `run_workflow.py --url http://127.0.0.1:8188`: executed in 11 min 29 s with `resolution=4096 mix_precision=true Subdivisions=2`; history `success`; `--out` downloaded `blockLP_quad.ply` (1,200 quads, closed, same bounding box as the input in Blender) and `blockLP_layout.glb`.
- `test_run_workflow.py`: OK. Offline `--dump-api` and `--list-vars`: OK.

### Highpoly verification (2026-11-17)

Windows, RTX 5070 Ti 16 GB, isolated torch 2.9.1+cu128; the same upstream pins with the bundled boundary and clustering patches.

- Full ComfyUI graph, including report and SkinTokens preview URL output: `success` in 9 min 36 s with `resolution=8192 mix_precision=false candidates=1 subdivisions=2 seed=750542357835878`.
- Watertight input: 1,605,830 vertices / 3,212,012 triangles. Output: 5,604 vertices / 5,600 quads; every face has four distinct valid indices, coordinates are finite, winding is consistent, and the mesh is watertight. FratioN 0.227961, EratioN 0.613981; visual quality and deformation suitability require separate review.
- Layout GLB: original vertex positions and triangle connectivity, predicted vertex colors, no UV atlas. Preview initialization benchmark on this input: 0.62 s, excluding neural field decoding. Server-side and downloaded PLY/GLB SHA-256 hashes match.
- `mise run check` and 28 retopology Python tests pass. `MeshBoundaryCheck` and `FaceClusteringCheck` pass in Release and Windows ASan builds; saved-field extraction completes without ASan diagnostics. Fresh patch application, upgrade from the boundary-only patch, and repeated application pass.

### Constraints discovered

| Item | Finding |
|---|---|
| Time on this GPU | About 12–14 minutes per candidate: model load ~4–7 min, sampling ~4.5 min, decode ~1 min, extraction seconds. VRAM pressure dominates; not representative of a free 16 GB+ GPU |
| Linux | Runner verified on WSL2 Ubuntu 22.04 (torch 2.9.1+cu130, g++ build of QuadTools, same GPU): 1,200 quads, FratioN 0.89, EratioN 0.95. Not run inside a Linux ComfyUI, and `install_squadgen.py` itself was only run on Windows (the Linux env was built by hand with the same commands) |
| `libopengl0` | Without `libOpenGL.so.0` pymeshlab cannot read meshes, upstream swallows the error and extraction fails later with "The input file does not exist!". The runner then exits non-zero; the installer now checks mesh loading |
| Quality JSON name | QuadQuality writes `extracted_quad_quadquality.json` (a list, one entry per component), not `extracted_quad.json` as the upstream README says |
| Submodules | `git clone --recurse-submodules` of SQuadGen fetches nothing: `.gitmodules` lists QuadTools and DualMesh-UDF but the tree has no gitlinks |
| Dependencies | Installing `timm` without pinning `torchvision` replaces torch 2.9.1 with the latest CPU build; the installer pins both and asserts the build |
| PLY inspection | Inspect raw polygon indices to count quads: triangulating loaders change the face count. In trimesh 5.2, `load_mesh` can also fail when copying quad face colors; raw `trimesh.exchange.ply.load_ply` preserves the polygon records |
| Not tested | `candidates>1` through ComfyUI; reliable output quality across multi-part, non-manifold or organic inputs; latest vertex-color/clustering changes in Linux GPU inference |
