# Installer reference

Start with the [shared uv setup](../install.md). On Linux, the full node sync and [container scripts](#linux-container-scripts) target Python 3.13 / Torch 2.11 with cu130 or cu128, and still accept an existing Python 3.12 / Torch 2.8 / cu128 runtime. On Windows, the full node sync targets the separate Python 3.12 / Torch 2.8 / cu128 stack. Do not run it on a Windows cu130 checkout; follow the [3D recipes](uv-3d.md) instead.

## Model catalog

Use `-Only` with section names from [models.txt](../models.txt). To combine groups, quote a comma-separated list. Preview the selection first, then remove `-DryRun` to download.

```powershell
pwsh skills/total-comfy/install_models.ps1 -ComfyUI .local/ComfyUI -ModelsDir .local/models -Only 'vecshape,direct3d-v3' -DryRun
```

Without `-ModelsDir`, weights go under the checkout’s `models/`. Use the same shared root across incremental installs. `-Only` preserves other registered folders and rejects `-Delete` and `-Skip`. Use `-List <file>` for a custom catalog; never combine a partial catalog with `-Delete`.

[models.txt](../models.txt) → [install_models.ps1](../install_models.ps1) downloads active entries (~278 GiB for the entire catalog) into `-ModelsDir` and refuses to start if missing files exceed free space.

- **Shared path discovery:** Generates a block in `<ComfyUI>/extra_model_paths.yaml` (preserving the rest of the file). Lines marked `comfy` (SkinTokens, Trellis2 DINOv3, SnapRef Moss, VecShape) link `<ComfyUI>/models/<folder>` → `<ModelsDir>/<folder>` (junction on Windows, symlink on Linux).
- **Scripted & linked sections:** Active sections may also declare `[windows|linux] keep <dir>` (protected from `-Delete`), `link <comfy-relpath> -> <models-relpath>` (junction/symlink), and `installer <script> [args...]` (runs `.py` via ComfyUI Python or `.ps1` via pwsh after URL downloads, skipped by `-DryRun`).
- **Existing local models:** Listed files still in `<ComfyUI>/models` are moved into `-ModelsDir` instead of re-downloaded. Keep `<ComfyUI>/models` for unlisted or runtime-managed weights.
- **Flags:**
  - `-DryRun`: per-file size, total, to download/move, and free space.
  - `-Skip <section>,...`: omit unused weight groups (section names are stable across workflow renames).
  - `-Delete`: delete files in `-ModelsDir` not active in `models.txt` (including commented-out, unlisted, and `-Skip`-excluded entries) and prune empty folders before checking free space and downloading. `.part` files for active entries and placeholders (`put_*_here`, `.gitkeep`, `.gitignore`) are preserved. When `-ModelsDir` is separate, `<ComfyUI>/models` is never deleted; when `-ModelsDir` is omitted (defaulting to `<ComfyUI>/models`), unlisted or runtime-managed weights inside it are also deleted. Preview with `-Delete -DryRun` first—personal LoRAs or non-catalog weights stored in `-ModelsDir` will also be listed for deletion.

| Section | Used by | GiB |
|---|---|---|
| `p-h3` | `image-edit-ph3` | 35.3 |
| `moss` | `text-to-image-moss` (MossYume v0.2 BF16) | 27.8 (9.47 if `qwen3.5_9b_bf16` and `flux2-vae` are already installed) |
| `moss-snapref` | `ref-to-image-moss-snapref` | 28.0 (10.0 if `qwen3.5_9b_bf16` is already installed) |
| `pixel-art` | `pixel-art-moss` (MOSS SFT BF16) | 17.9 (17.6 if `flux2-vae` is already installed) |
| `qwen` | `image-edit-qwen` | 39.0 |
| `krea2` | `text-to-image-krea2` | 17.7 + anime model (12.6, gated, needs `HF_TOKEN`) |
| `video` | `video-gen-minimaxh3` | 39.1 |
| `video-postprocess` | `video-postprocess` | 3.7 |
| `lora-caption` | Qwen3-VL for LoRA auto-captioning (no bundled workflow) | 8.7 |
| `basic-texture` | `3d-texture-ultratex` | 9.5 + Klein (gated, needs `HF_TOKEN`) |
| `highpoly` | `3d-gen-pixal3d` / `3d-gen-pixal3d-mv` | 26.09 |
| `vecshape` | `3d-gen-vecshape` (INT8 + DINOv2-L + BiRefNet) | 6.58 (5.75 if `birefnet` is already installed) |
| `direct3d-v3` | `3d-refine-direct3d-v3` / `3d-refine-direct3d-v3-mv` (ComfyUI built-in Direct3D-V3 1.1 INT8 512/1024/1536 + DINOv3 ViT-H/16+ + BiRefNet) | 6.81 (5.99 if `birefnet` is already installed) |
| `hi3d` | `3d-refine-hi3d` | 9.9 |
| `rigging` | `3d-rig-skintokens` | 1.5 |
| `retopology` | `3d-retopo-squadgen` | 3.8 |
| `animating` | `3d-animate-mocapanything` | 2.4 |
| `hairdeck` | `3d-hair-hairdeck` (`keep`/`link` + `download_weights.py`; gated `sam3` + `dinov3` need `HF_TOKEN`) | ~5.8 |

## Reaching ComfyUI

Keep `127.0.0.1`. ComfyUI has no auth, so never expose the port publicly.
- **SSH:** `ssh -L 8188:127.0.0.1:8188 <host>`, then open `http://127.0.0.1:8188`.
- **Jupyter / code-server / Kubeflow:** `https://<notebook-url>/proxy/8188/`. The proxy decodes `%2F` into `/`, which breaks ComfyUI's `/userdata/{file}` route; `comfy_launch.py` patches it at launch, so saved workflows open normally. It also breaks `/` inside query values, so `/view?subfolder=a/b` cannot reach nested output folders; `comfy_launch.py` adds a `/view/{type}/{subfolder/.../filename}` route and `run_workflow.py` downloads nested outputs through it.
- **Direct tunnel:** `kubectl port-forward -n <namespace> pod/<pod-name> 8188:8188`, or add port `8188` in the VS Code Remote **PORTS** tab.
- **Colab:** `google.colab.output.serve_kernel_port_as_window(8188)`. Keep the tab with the terminal open; on some hosts closing it stops the session.
- If the proxy returns its login page instead of the API, renew the session before calling `run_workflow.py --url`.

Download models on the server rather than uploading them. Move small files with the IDE file explorer, or `scp`/`rsync`.

## Node selection

Pass destination names from [nodes.txt](../nodes.txt) to `-Only` (the path after `->`, otherwise the repository name). Previewing lists the platform-specific repositories, pins and install hooks without cloning or running them. A selection does not add other repositories automatically.

```powershell
pwsh skills/total-comfy/install_nodes.ps1 -ComfyUI .local/ComfyUI -Only ComfyUI-VecShape -DryRun
```

### Full node sync

[nodes.txt](../nodes.txt) → [install_nodes.ps1](../install_nodes.ps1). Add `owner/repo` (latest) or `owner/repo@<commit>` (pinned) and rerun.

- Pinned lines always check out their commit; unpinned lines install at the latest commit and stay there unless `-Update` is passed.
- `requirements.txt` and `!` scripts run after install or commit change (failed nodes retry next run). `installer <path>` replaces requirements with a skill-relative Python script passed the node directory; changing that script invalidates the stamp.
- Windows NVIDIA VFX uses `uv` on `PATH` to install binary wheels directly from `https://pypi.nvidia.com`, avoiding the PyPI placeholder's build backend on embedded Python.
- `-Update`: move all unpinned nodes (including `3HoComfyCustomNodes`) to their latest remote default-branch commit in detached HEAD; pins stay fixed.
- `-Force`: rerun requirements/scripts at each node's current commit (**does not fetch code**; combine `-Update -Force` only when intending both).
- `-Python <path>`: select an explicit interpreter instead of automatic discovery.
- A final `pip check` reports shared-environment conflicts (exits 1 if any node failed or conflicts remain). Completion stamps do not guarantee cross-package compatibility, and `~umpy*` leftovers / scripts-not-on-PATH warnings must be inspected manually with ComfyUI closed.

## Auto-installed runtimes

SQuadGen and MoCapAnything use independent Python environments.

### SkinTokens

The same recipe runs on Windows and Linux. Uses shared ComfyUI NumPy **2.3.2** and isolated Blender dependencies with NumPy **2.5.4** outside the Blender installation; use **Headless (Blender)** in `3d-rig-skintokens`. Do not run SkinTokens' upstream requirements/installer or Manager reinstall (can restore `numpy<2`). [Validation and patch maintenance](validation.md#skintokens-on-windows).

### Hi3D (optional refinement)

For Windows cu130, see the [extension matrix](uv-3d.md#windows-extension-matrix). Otherwise the node sync installs the pinned local-folder loader on Linux x86_64 and Windows cu128 (CUDA SM 8.0+). It keeps existing FlashAttention, Triton and spconv builds, installs missing ones from the pinned table in [install_cuda_wheels.py](../install_cuda_wheels.py), and verifies a Hi3D sparse convolution on the GPU before recording success. `[hi3d]` in `models.txt` installs the eight official Hi3D files plus DINOv2 and CLIP encoders under `hi3d/` (pass `-Skip hi3d` to omit). Restart ComfyUI after syncing nodes and refresh UI copies with `install_workflows.ps1` if needed.

[Hi3D Open License v1.0 §9](https://github.com/hi3d-official/Hi3Dv1.0/blob/13657ad09afaa92e350b461a1cd66399e44a59c4/LICENSE): shipping only the resulting game assets is distinct from shipping the code/weights or offering generation to players; source images, coarse generators, and external encoders retain their own terms.

### Retopology runtime (SQuadGen)

SQuadGen needs Torch 2.9.1, so `install_nodes.ps1` runs `comfy_3ho_retopo/install_squadgen.py` from `3HoComfyCustomNodes` to build an isolated runtime called via subprocess.

- **Location:** `$SQUADGEN_HOME`, default `custom_nodes/3HoComfyCustomNodes/comfy_3ho_retopo/.squadgen` (set for both install and ComfyUI if moved).
- **Contents:** `src/` (`microsoft/SQuadGen` `b00a83b6f2068b9e66cbf195978dbe9c084108ee` + `QuadTools4SquadGen` `79690defa830dbfe97f01a05945761ed057322aa`, both MIT) and `venv/` (Python 3.10, Torch 2.9.1+cu128 on both OSes).
- **Needs on `PATH`:** `git`, `uv`, a C++17 compiler (MSVC or g++; uses `uvx cmake` if `cmake` is absent). Linux also needs `libopengl0` (installed by `apt_packages.sh`).
- **Existing 3Ho install / proxy:** Only reruns when the repo commit changes (force with `install_nodes.ps1 -Force`). Sets `UV_SYSTEM_CERTS`/`UV_NATIVE_TLS` for TLS-inspecting proxies. Differs from upstream `setup.sh` (no `sudo apt-get`, no `Pillow==8.3.2`, no `nvdiffrast`, no training packages; clones QuadTools separately).

### Animation runtime (MoCapAnything V2)

MoCapAnything V2 pins Torch 2.9.0, so `install_nodes.ps1` runs `comfy_3ho_anim/install_mocapanything.py` to build its own venv called by `MoCapAnything3Ho`.

- **Location:** `$MOCAPANYTHING_HOME`, default `custom_nodes/3HoComfyCustomNodes/comfy_3ho_anim/.mocapanything` (set for both install and ComfyUI if moved).
- **Contents:** `src/` (`phongdaot/MocapAnything` `c99fb22c2f6001958c73c197065322b98ca0b93b`, MIT) and `venv/` (Python 3.10, Torch 2.9.0+cu128). Per-rig preprocessing is cached in `<home>/rigs`.
- **Models & exclusions:** `[animating]` puts the checkpoint (`kehong/MoCapAnythingV2-weights`, MIT, 464 MB), `t5-base/`, and `dinov2-large/` (~2 GB) in `models/mocapanything` and runs with `HF_HUB_OFFLINE=1`. BRIA RMBG-1.4 and TripoSG are not installed (the workflow mattes with BiRefNet).
- **Needs on `PATH`:** `git`, `uv`, and Blender 4.x/5.x (or `MOCAPANYTHING_BLENDER_PATH`) at run time. Force rebuild with `install_nodes.ps1 -Force`.

## Linux container scripts

Follow the [command sequence](../install.md#linux-container). Keep this repository on the persistent volume (`$ROOT`, default `/data1`), because the container root (`/`, `/usr`, `/root`) resets on restart.

- `setup_once.sh` installs apt X libraries, uv, nvcc, pwsh and Blender, then creates `$ROOT/ComfyUI` with [setup_uv.py](../setup_uv.py). The CUDA Toolkit follows the ComfyUI runtime: an existing one keeps its Torch build, a new one gets cu130 on driver R580 or later and cu128 otherwise. `python setup_uv.py <dir> --print-backend` shows the choice.
- On cu128 it also runs [install_comfy_kitchen.py](../install_comfy_kitchen.py): the PyPI comfy-kitchen is CUDA 13 only, so its INT8 kernels are rebuilt for CUDA 12.8 and `comfy_launch.py` enables them. The startup log then shows `comfy-kitchen CUDA extension enabled (CUDA 12 build)`. Rerun it after an update replaces the comfy-kitchen package. On one RTX 3050, a 4096×4096 `int8_linear` over 4096 tokens took 3.0 ms, against 16.2 ms for the fallback.
- Set `COMFY_DIR` for every script to use a folder other than `$ROOT/ComfyUI`. Toolkits live in `$ROOT/opt/mamba/envs/<cu130|cu128>`, and `$ROOT/opt/cuda` links to the one in use. It matches one runtime at a time; rerun `setup_once.sh` with the other `COMFY_DIR` before building nodes there.
- `install_workflows.sh` copies `workflows/*.json` with `/` model paths; the originals use `\` and show missing models in the UI. Rerun it after the workflows change.
- [linux/init.sh](../linux/init.sh) registers itself in `~/.bashrc`, restores `PATH` and `CUDA_HOME`, and keeps uv/pip/HF/torch caches on `$ROOT`. On a fresh pod it reinstalls system packages through [apt_packages.sh](../linux/apt_packages.sh) (`sudo -n`, log: `$ROOT/logs/apt_packages.log`, stamp: `/var/tmp/3ho-apt-packages.done`). If that warns, rerun `setup_once.sh`.

Checks:
```bash
source <skill>/linux/init.sh && cd "${COMFY_DIR:-$ROOT/ComfyUI}" && . .venv/bin/activate
python -c "import torch; print(torch.__version__, torch.cuda.get_device_name())"
python -c "import torch, cumesh, o_voxel, flash_attn, fillhole_cpp, cudavoxelize; print('3D extensions OK')"
xvfb-run -a python -c "import moderngl; c=moderngl.create_standalone_context(require=330); print(c.info['GL_RENDERER'])"
python -c "import sys; sys.path.insert(0,'custom_nodes/ComfyUI-UltraTex'); from ultratex_core.optim import check_sparse_attention as c; print(c() or 'OK')"
```

For archived Highpoly workflows requiring WTiVo, see [the archive](../workflows/deprecated/README.md).
