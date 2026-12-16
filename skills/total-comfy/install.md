# Install and update

Covers every bundled workflow on [Windows (Easy-Install)](#windows) and in [Linux GPU containers](#linux-container). All scripts use pwsh 7; Linux gets thin `.sh` wrappers in [linux/](linux/).

- **Start ComfyUI through [start_comfy.ps1](start_comfy.ps1)** (`linux/start_comfy.sh` on Linux). Trellis2/Pixal3D force Torch `cu128` while ComfyUI expects `cu130+`, so [comfy_launch.py](comfy_launch.py) disables the `comfy-kitchen` CUDA extension at runtime when Torch CUDA < 13 and survives ComfyUI updates (`COMFY_KITCHEN_GUARD`, `COMFY_SOURCE_PATCHES` in its docstring; remove once `visualbruno/ComfyUI-Trellis2#184` ships `cu130` wheels).
- **One sync covers the catalog:** `install_nodes.ps1` and `install_models.ps1` install all core nodes (including VecShape and HairDeck; Direct3D-V3 1.1 uses ComfyUI built-in nodes), [models.txt](models.txt) weights (including symlinks/junctions and scripted workspaces), and isolated runtimes (SkinTokens, Hi3D, SQuadGen, MoCapAnything V2) on both Windows and Linux.
- **Disk budget:** ~278 GiB for all active `models.txt` sections (use `-Skip <section>,...` to trim), plus ~30 GiB on the same disk for venv, CUDA toolkit, Blender, and caches (~5.4 GiB for the SQuadGen runtime on Windows).

## Windows

Run everything as a normal user (not admin) in a local ASCII path such as `<WORKSPACE_DIR>/`. Close ComfyUI before each step.

### Prerequisites

- **PowerShell 7:** `winget install Microsoft.PowerShell`
- **uv:** `winget install astral-sh.uv`
- **git** on `PATH`
- **C++17 compiler / MSVC Build Tools** (required by `install_nodes.ps1`, SQuadGen, and MoCapAnything V2)
- **Blender 5.2.x** on `PATH` (required by Rigging, mesh tools, and runtime installers)
- **Easy-Install:** `ComfyUI-Easy-Install.bat` and `Helper-CEI.zip` (`Tavris1/ComfyUI-Easy-Install` v3.26.0)

### Setup steps

All paths below are relative to the `ComfyUI-Easy-Install\` folder created in step 1.

1. **Base:** Put `ComfyUI-Easy-Install.bat` and `Helper-CEI.zip` in the same folder and double-click the `.bat`. In pwsh 7, move into `ComfyUI-Easy-Install\` and point `$skill` to this skill folder:
   ```powershell
   cd .\ComfyUI-Easy-Install
   $skill = "skills/total-comfy"
   ```
2. **Torch (`2.8.0+cu128`):** Run `Add-Ons\Torch-Pack\Torch 2.8.0+cu128.bat` (the CuMesh wheel requires Torch 2.7, 2.8, or 2.10).
3. **Attention:** Run `Add-Ons\SageAttention-Multi (v2.2.0 and v3).bat` and `Add-Ons\FlashAttention.bat`.
4. **Trellis2 (pinned CuMesh add-on):**
   1. Copy `Add-Ons\Trellis2 + Pixal3D @visualbruno (requires Torch 2.8.0+cu128).bat` to `Add-Ons\Trellis2 (pinned).bat`.
   2. Right after `git.exe clone ...ComfyUI-Trellis2`, insert:
      ```bat
      git.exe -C %DIR_LVL%ComfyUI\custom_nodes\ComfyUI-Trellis2 checkout --quiet b0e84c0f29857a444e8bcb5b9be2ea218e96efd0 || (echo pin failed&pause&exit /b 1)
      ```
   3. In the `remeshing.py` URL, replace `/main/` with `/d10e54c30ddd03d11472c1431693f985501c7966/`.
   4. Run `Add-Ons\Trellis2 (pinned).bat`.
5. **UltraTex** (downloads its own models; use a Read-scope `HF_TOKEN` for Klein and revoke it after step 7 if syncing gated sections such as `[krea2]` anime or `[basic-texture]` Klein):
   ```powershell
   curl.exe -fL -o .\Add-Ons\Install-UltraTex.bat https://raw.githubusercontent.com/pixelartistry/PixelArtistry-UltraTex/64eb9ad10454a51be1c88a7a879b839ced0475c9/Install-UltraTex.bat
   (Get-FileHash .\Add-Ons\Install-UltraTex.bat).Hash   # must be 527E5235861E6FCAAA5FD6CA206536F0869C05A56E6890F8E2442EAE10578D82
   .\Add-Ons\Install-UltraTex.bat
   ```
6. **Cleanup:** Delete `python_embeded\pip.ini` (it disables PyPI TLS checks) before installing Python packages.
7. **Sync nodes, models, and workflows** (this also configures SkinTokens, Hi3D, SQuadGen, and MoCapAnything V2; pass `-Skip <section>,...` to omit unused model groups):
   ```powershell
   pwsh "$skill/install_nodes.ps1" -ComfyUI .\ComfyUI
   pwsh "$skill/install_models.ps1" -ComfyUI .\ComfyUI -ModelsDir <MODELS_DIR> -DryRun
   pwsh "$skill/install_models.ps1" -ComfyUI .\ComfyUI -ModelsDir <MODELS_DIR>
   pwsh "$skill/install_workflows.ps1" -ComfyUI .\ComfyUI
   ```
8. **Run ComfyUI** (instead of the stock `Start ComfyUI*.bat`, which skip the guard):
   ```powershell
   pwsh "$skill/start_comfy.ps1" -ComfyDir .\ComfyUI                                                 # default: --windows-standalone-build
   pwsh "$skill/start_comfy.ps1" -ComfyDir .\ComfyUI --disable-dynamic-vram --use-sage-attention     # custom flags replace default
   ```
   `ComfyUI-Manager` loads as the legacy git UI by default (no `--enable-manager`); add `--enable-manager --windows-standalone-build` for the new UI, and never use Manager **Update All** (see [Update](#update)).

## Linux container

Requires working `nvidia-smi`, `sudo`, and `apt-get`. Keep this skill folder on the persistent volume (`$ROOT`), because the container root (`/`, `/usr`, `/root`) resets on restart.

```bash
export ROOT=/data1
<skill>/linux/setup_once.sh             # apt X libs, nvcc, pwsh, uv, Blender, ComfyUI + venv. Once per persistent volume.
<skill>/linux/install_nodes.sh
<skill>/linux/install_models.sh -DryRun # check sizes vs. free space, then run again without -DryRun
<skill>/linux/install_workflows.sh      # copies workflows/*.json with "/" model paths; the originals use "\" and show missing models in the UI. Rerun after the workflows change.
<skill>/linux/start_comfy.sh            # foreground on 127.0.0.1:8188; --bg (log: $ROOT/logs/comfyui.log) / --stop
```

`setup_once.sh` registers [linux/init.sh](linux/init.sh) in `~/.bashrc` to restore `PATH` and `CUDA_HOME` and keep uv/pip/HF/torch caches on `$ROOT`. On a fresh pod, the first `init.sh` reinstalls system packages via [apt_packages.sh](linux/apt_packages.sh) (`sudo -n`, log: `$ROOT/logs/apt_packages.log`, stamped at `/var/tmp/3ho-apt-packages.done`); if that warns, rerun `setup_once.sh`.

Checks:
```bash
source <skill>/linux/init.sh && cd "$ROOT/ComfyUI" && . .venv/bin/activate
python -c "import cumesh; print('cumesh OK')"
xvfb-run -a python -c "import moderngl; c=moderngl.create_standalone_context(require=330); print(c.info['GL_RENDERER'])"
python -c "import sys; sys.path.insert(0,'custom_nodes/ComfyUI-UltraTex'); from ultratex_core.optim import check_sparse_attention as c; print(c() or 'OK')"
```

### Reaching ComfyUI

Keep `127.0.0.1`. ComfyUI has no auth, so never expose the port publicly.
- **SSH:** `ssh -L 8188:127.0.0.1:8188 <host>`, then open `http://127.0.0.1:8188`.
- **Jupyter / code-server / Kubeflow:** `https://<notebook-url>/proxy/8188/`. The proxy decodes `%2F` into `/`, which breaks ComfyUI's `/userdata/{file}` route; `comfy_launch.py` patches it at launch, so saved workflows open normally. It also breaks `/` inside query values, so `/view?subfolder=a/b` cannot reach nested output folders; `comfy_launch.py` adds a `/view/{type}/{subfolder/.../filename}` route and `run_workflow.py` downloads nested outputs through it.
- **Direct tunnel:** `kubectl port-forward -n <namespace> pod/<pod-name> 8188:8188`, or add port `8188` in the VS Code Remote **PORTS** tab.
- **Colab:** `google.colab.output.serve_kernel_port_as_window(8188)`. Keep the tab with the terminal open; on some hosts closing it stops the session.
- `run_workflow.py --url` through a login proxy is untested. The proxy may answer with its login page instead of the API.

Download models on the server rather than uploading them. Move small files with the IDE file explorer, or `scp`/`rsync`.

## Update

- **Never use** "Update ComfyUI and Nodes.bat" or Manager "Update All": they move pinned nodes to the latest code (rerun `install_nodes.ps1` to put pins back).
- **Never use** `Update Easy-Install.bat` without reviewing the release first; it overwrites the stock `Add-Ons\*.bat` (`Trellis2 (pinned).bat` survives).
- **ComfyUI core:**
  - Windows: `Update ComfyUI.bat` (latest version).
  - Linux: `cd "$ROOT/ComfyUI" && git pull && VIRTUAL_ENV="$PWD/.venv" uv pip install -r requirements.txt -r manager_requirements.txt` (if detached on a tag, run `git checkout master` once first).
- **Nodes:** Review new code before moving a pin in `nodes.txt`, then rerun `install_nodes.ps1` (add `-Update` to advance **unpinned** nodes such as `3HoComfyCustomNodes`):
  ```powershell
  $n = "custom_nodes/<folder>"
  git -C $n fetch origin; git -C $n log --oneline HEAD..origin/HEAD; git -C $n diff HEAD origin/HEAD
  ```
- **Trellis2:** Update both hashes in `Trellis2 (pinned).bat`, rerun it, then rerun `install_nodes.ps1 -Force`.
- **UltraTex (Windows):** Download the new commit from step 5, verify its SHA-256, and rerun.
- **Torch (Windows):** A Torch-Pack script also reinstalls Sage/Flash. Stay on 2.8 for the CuMesh wheel.

## Reference

### Models and install_models.ps1

[models.txt](models.txt) → [install_models.ps1](install_models.ps1) downloads active entries into `-ModelsDir` and refuses to start if missing files exceed free space.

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
| `highpoly` | `3d-gen-pixal3d` / `3d-gen-pixal3d-mv` | 34.9 |
| `vecshape` | `3d-gen-vecshape` (INT8 + DINOv2-L + BiRefNet) | 6.17 (5.75 if `birefnet` is already installed) |
| `direct3d-v3` | `3d-refine-direct3d-v3` / `3d-refine-direct3d-v3-mv` (ComfyUI built-in Direct3D-V3 1.1 INT8 512/1024/1536 + DINOv3 ViT-H/16+ + BiRefNet) | 6.81 (5.99 if `birefnet` is already installed) |
| `hi3d` | `3d-refine-hi3d` | 9.9 |
| `rigging` | `3d-rig-skintokens` | 1.5 |
| `retopology` | `3d-retopo-squadgen` | 3.8 |
| `animating` | `3d-animate-mocapanything` | 2.4 |
| `hairdeck` | `3d-hair-hairdeck` (`keep`/`link` + `download_weights.py`; gated `sam3` + `dinov3` need `HF_TOKEN`) | ~5.8 |

### Nodes and install_nodes.ps1

[nodes.txt](nodes.txt) → [install_nodes.ps1](install_nodes.ps1). Add `owner/repo` (latest) or `owner/repo@<commit>` (pinned) and rerun.

- Pinned lines always check out their commit; unpinned lines install at the latest commit and stay there unless `-Update` is passed.
- `requirements.txt` and `!` scripts run after install or commit change (failed nodes retry next run). `installer <path>` replaces requirements with a skill-relative Python script passed the node directory; changing that script invalidates the stamp.
- Windows NVIDIA VFX uses `uv` on `PATH` to install binary wheels directly from `https://pypi.nvidia.com`, avoiding the PyPI placeholder's build backend on embedded Python.
- `-Update`: move all unpinned nodes (including `3HoComfyCustomNodes`) to their latest remote default-branch commit in detached HEAD; pins stay fixed.
- `-Force`: rerun requirements/scripts at each node's current commit (**does not fetch code**; combine `-Update -Force` only when intending both).
- `-Python <path>`: override ComfyUI python if not `..\python_embeded` or `.venv`.
- A final `pip check` reports shared-environment conflicts (exits 1 if any node failed or conflicts remain). Completion stamps do not guarantee cross-package compatibility, and `~umpy*` leftovers / scripts-not-on-PATH warnings must be inspected manually with ComfyUI closed.

### Auto-installed runtimes

All four below are configured automatically by `install_nodes.ps1` and `install_models.ps1`.

#### SkinTokens (Windows)

Uses shared ComfyUI NumPy **2.3.2** and isolated Blender dependencies with NumPy **2.5.4** outside Program Files; use **Headless (Blender)** in `3d-rig-skintokens`. Do not run SkinTokens' upstream requirements/installer or Manager reinstall (can restore `numpy<2`). [Validation and patch maintenance](references/validation.md#skintokens-on-windows).

#### Hi3D (optional refinement)

The node sync installs the pinned local-folder loader and shared recipe for Windows Easy-Install and Linux x86_64 GPU containers (CPython 3.12, Torch 2.8/cu128, CUDA SM 8.0+). It keeps existing FlashAttention/Triton builds (installing FlashAttention 2.8.3 on the Linux stack when absent), installs `spconv-cu126==2.3.8` and `cumm-cu126==0.7.11` if absent, and verifies a Hi3D sparse convolution on the GPU before recording success. `[hi3d]` in `models.txt` installs the eight official Hi3D files plus DINOv2 and CLIP encoders under `hi3d/` (pass `-Skip hi3d` to omit). Restart ComfyUI after syncing nodes and refresh UI copies with `install_workflows.ps1` if needed.

[Hi3D Open License v1.0 §9](https://github.com/hi3d-official/Hi3Dv1.0/blob/13657ad09afaa92e350b461a1cd66399e44a59c4/LICENSE): shipping only the resulting game assets is distinct from shipping the code/weights or offering generation to players; source images, coarse generators, and external encoders retain their own terms.

#### Retopology runtime (SQuadGen)

SQuadGen needs Torch 2.9.1, so `install_nodes.ps1` runs `comfy_3ho_retopo/install_squadgen.py` from `3HoComfyCustomNodes` to build an isolated runtime called via subprocess.

- **Location:** `$SQUADGEN_HOME`, default `custom_nodes/3HoComfyCustomNodes/comfy_3ho_retopo/.squadgen` (set for both install and ComfyUI if moved).
- **Contents:** `src/` (`microsoft/SQuadGen` `b00a83b6f2068b9e66cbf195978dbe9c084108ee` + `QuadTools4SquadGen` `79690defa830dbfe97f01a05945761ed057322aa`, both MIT) and `venv/` (Python 3.10, Torch 2.9.1+cu128 on both OSes).
- **Needs on `PATH`:** `git`, `uv`, a C++17 compiler (MSVC or g++; uses `uvx cmake` if `cmake` is absent). Linux also needs `libopengl0` (installed by `apt_packages.sh`).
- **Existing 3Ho install / proxy:** Only reruns when the repo commit changes (force with `install_nodes.ps1 -Force`). Sets `UV_SYSTEM_CERTS`/`UV_NATIVE_TLS` for TLS-inspecting proxies. Differs from upstream `setup.sh` (no `sudo apt-get`, no `Pillow==8.3.2`, no `nvdiffrast`, no training packages; clones QuadTools separately).

#### Animation runtime (MoCapAnything V2)

MoCapAnything V2 pins Torch 2.9.0, so `install_nodes.ps1` runs `comfy_3ho_anim/install_mocapanything.py` to build its own venv called by `MoCapAnything3Ho`.

- **Location:** `$MOCAPANYTHING_HOME`, default `custom_nodes/3HoComfyCustomNodes/comfy_3ho_anim/.mocapanything` (set for both install and ComfyUI if moved).
- **Contents:** `src/` (`phongdaot/MocapAnything` `c99fb22c2f6001958c73c197065322b98ca0b93b`, MIT) and `venv/` (Python 3.10, Torch 2.9.0+cu128). Per-rig preprocessing is cached in `<home>/rigs`.
- **Models & exclusions:** `[animating]` puts the checkpoint (`kehong/MoCapAnythingV2-weights`, MIT, 464 MB), `t5-base/`, and `dinov2-large/` (~2 GB) in `models/mocapanything` and runs with `HF_HUB_OFFLINE=1`. BRIA RMBG-1.4 and TripoSG are not installed (the workflow mattes with BiRefNet).
- **Needs on `PATH`:** `git`, `uv`, and Blender 4.x/5.x (or `MOCAPANYTHING_BLENDER_PATH`) at run time. Force rebuild with `install_nodes.ps1 -Force`.

### Windows pins and legacy tools

Security-reviewed: Easy-Install, UltraTex, Trellis2, CuMesh (plus the legacy Watertight installer). Not reviewed: the other nodes in `nodes.txt`.

| Windows-only pin | |
|---|---|
| Easy-Install | `Tavris1/ComfyUI-Easy-Install` v3.26.0 |
| Trellis2 add-on (CuMesh wheel) | `visualbruno/ComfyUI-Trellis2` `b0e84c0f29857a444e8bcb5b9be2ea218e96efd0`, CuMesh `d10e54c30ddd03d11472c1431693f985501c7966` |
| UltraTex installer | `pixelartistry/PixelArtistry-UltraTex` `64eb9ad10454a51be1c88a7a879b839ced0475c9` |

For archived `Highpoly` workflows requiring WTiVo on Windows, see [workflows/deprecated/README.md](workflows/deprecated/README.md).
