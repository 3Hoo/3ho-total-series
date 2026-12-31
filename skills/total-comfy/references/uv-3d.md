# Adding 3D nodes to an isolated CUDA 13 checkout

Start with the [shared uv setup](../install.md#1-공식-comfyui-설치). Add only the nodes needed for the selected workflow and check their licenses separately.

## Configure the checkout

- Point `--comfy-dir`, `-ComfyDir` and the matching Python executable at the **new** checkout. Reuse shared weights, not another installation’s `custom_nodes` or Python environment.
- Launch with `--disable-all-custom-nodes --whitelist-custom-nodes <folder> ...` when testing extensions. Mount only the model folders needed for that run. `--offline` disables ComfyUI partner APIs, not arbitrary extension downloads. Set `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`, and check for any other automatic downloads before importing a node.
- Use `uv pip install --python <venv-python> --torch-backend cu130` for the selected dependencies. Keep the base Torch, torchvision and Transformers pins. Run `uv pip check --python <venv-python>` and the base `--check` after changes. A passing dependency check does not test the CUDA kernels.

## Shared Windows and Linux paths

**Direct3D-V3 1.1, native.** Use the [single-view graph](../workflows/3d-refine-direct3d-v3.md). To reproduce the two-stage 16 GB test, override `--set '145.inputs.samples=["141",0]'` (or `--set '175.inputs.samples=["171",0]'` for [four views](../workflows/3d-refine-direct3d-v3-mv.md)) to decode the 1024 sampler, not the 1536 sampler. Confirm the effective link with `--dump-api` before submitting. Use `--var RemoveBackground=false` for a true alpha cutout. The 1536 nodes can remain in the graph but are no longer ancestors of the save node. Save 1024 separately before attempting 1536.

**Pixal3D, native.** Use [manual horizontal FOV](../workflows/3d-gen-pixal3d.md) and verified RGBA instead of the noncommercial MoGe2 estimator. For the single-view 1024 comparison also set `--set 4422.inputs.target_resolution=1024`. A narrow FOV approximates orthographic input; it is not an appropriate constant for every reference.

**VecShape.** The [visualbruno fork’s NOTICE](https://github.com/visualbruno/ComfyUI-VecShape/blob/c25106be7d94e15d83ae6cc05f7f2d3ee6e1a355/NOTICE) retains FlashVDM terms excluding South Korea. Use `Mstafa-awad/VecShape-ComfyUI-nodes` at `3afe2c5b9dfb72bb77a5b35ee727d23457c8b9a8`, folder `custom_nodes/ComfyUI-VecShape`. Supply `models/VecShape_int8` and `models/facebook/dinov2-large` from the [VecShape section](../models.txt). A directory junction on Windows or symlink on Linux works. The tested [graph](../workflows/3d-gen-vecshape.md) overrides are `--var RemoveBackground=false --set 7.inputs.decoder_attention=sdpa --set 9.inputs.marching_cubes=cpu`. This route does not need FlashAttention, SageAttention or diso.

## Windows extension matrix

The following are **CPython 3.13, Windows x64, Torch 2.10.0+cu130** combinations. Verify the source, ABI, license and SHA-256 of third-party binaries before installation. Do not use Windows wheels in a Linux container. Keep the checkout’s Torch pin when installing extensions.

| Extension | Checkout and dependencies |
|---|---|
| [TRELLIS.2](../workflows/3d-gen-trellis2-visualbruno.md) | [visualbruno/ComfyUI-Trellis2](https://github.com/visualbruno/ComfyUI-Trellis2/tree/b0e84c0f29857a444e8bcb5b9be2ea218e96efd0) in `custom_nodes/ComfyUI-Trellis2`. Use the `cp313` wheels for `cumesh`, `flex_gemm`, `o_voxel` and `nvdiffrast` from `wheels/Windows/Torch2100/CUDA 13.1` ([SDK vs runtime](https://github.com/visualbruno/ComfyUI-Trellis2/issues/131#issuecomment-4121710497)). Requires FlashAttention, Triton and the node's Python dependencies. The package imports MeshLib even when the graph uses only CuMesh; review that dependency before production. Do not select the bundled Pixal3D branch: its estimator is noncommercial and the [NATTEN wheel has a Blackwell issue](https://github.com/visualbruno/ComfyUI-Trellis2/issues/187). |
| [Direct3D-V3, visualbruno](../workflows/3d-refine-direct3d-v3-visualbruno.md) | [Geometry-only revision](https://github.com/visualbruno/ComfyUI-Direct3D-V3/tree/e83a652b2301052b7113f83fd037c57f883fed78) in `custom_nodes/ComfyUI-Direct3D-V3`. Install its requirements, FlashAttention and both `torch2.10.cu130-cp313` wheels (`cudavoxelize`, `fillhole_cpp`) from `wheels/windows` before starting. The upstream loader can run its installer at startup. Native Comfy-Org diffusion checkpoints are not a substitute for the wrapper's model directory. |
| [Hi3D](../workflows/3d-refine-hi3d.md) | [Local loader](https://github.com/visualbruno/ComfyUI-Hi3D/tree/15389b88ba0a209dd668df4c3cc9d7cbea339ec9) in `custom_nodes/ComfyUI-Hi3D`, `comfy_3ho_mesh` from [3HoComfyCustomNodes](https://github.com/3Hoo/3HoComfyCustomNodes/tree/55bc88b146a568d45273da7aca89632ef77e08e5), `accelerate`, FlashAttention, Triton and the `spconv` pair below. Confirm the [Hi3D agreement](https://huggingface.co/hi3d-official/Hi3Dv1.0/blob/main/LICENSE) and separate encoder rights. Use the local `hi3d` weights with auto-download off. No Hunyuan stage is required. |

The Windows run used `triton-windows==3.6.0.post26` and these community wheels, not an assumed match based on CUDA major version alone:

| Release | Windows wheel (`cp313-cp313-win_amd64`) | SHA-256 |
|---|---|---|
| [FlashAttention](https://github.com/mjun0812/flash-attention-prebuild-wheels/releases/tag/v0.7.13) | `flash_attn-2.8.3+cu130torch2.10` | `48f93be8988e1dfa9a0af0ab5c801a82cd99f134aca7a6a3d7ddd628f006bdb8` |
| [spconv](https://github.com/rathaROG/spconv-gpu/releases/tag/v2.4.0) | `spconv_cu130-2.4.0` | `61f166a02cb37a311890d9b1ccb2cc469f37234ad3880b5f4813b2c4a497d6f9` |
| [cumm](https://github.com/rathaROG/cumm-gpu/releases/tag/v0.9.0) | `cumm_cu130-0.9.0` | `23d72fbb710def17146d32c70d749115e47b78db8aedb3634199a1b4fc19ff51` |

## Linux builds

[install_nodes](../install.md#linux-container) installs these extensions on Python 3.13 / Torch 2.11, for both cu130 and cu128. The container scripts provide the CUDA Toolkit; elsewhere, put a matching `nvcc`, a C++ compiler and Ninja on `PATH` and set `CUDA_HOME` before running [install_nodes.ps1](../install_nodes.ps1).

| Extension | cu130 | cu128 |
|---|---|---|
| FlashAttention, spconv, cumm | [pinned wheels](../install_cuda_wheels.py) | [pinned wheels](../install_cuda_wheels.py) |
| TRELLIS.2: CuMesh, nvdiffrast, FlexGEMM, o_voxel | node's `Torch2110` wheels | built from the pinned sources in [nodes.txt](../nodes.txt) |
| Direct3D-V3, visualbruno: `fillhole_cpp`, `cudavoxelize` | built from the node's `third_party/` | node's bundled wheels |

`-Only ComfyUI-Trellis2` is enough when its wheels match. For a source build, also select its `ComfyUI-Trellis2/_build/...` entries. Builds target the installed GPU through `TORCH_CUDA_ARCH_LIST`. Never replace the shared Torch installation to resolve one missing extension.
