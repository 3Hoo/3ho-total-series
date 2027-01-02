# Deprecated workflows

These graphs retain their original IDs and settings for old jobs. They are not offered in the active catalog or installed by `install_workflows.ps1`. A saved bare name can still resolve to the archived graph; an explicit path must point to this directory. Do not rename an archived job to an active workflow without checking `--list-vars`, `--set` paths, output IDs and input-image conventions.

| Archived graph | Active route |
|---|---|
| [Pixal3D SV](3d-gen-pixal3d.md), [MV](3d-gen-pixal3d-mv.md), [VecShape](3d-gen-vecshape.md) | [Kandinsky3D SV](../3d-gen-kandinsky3d.md) or [TRELLIS.2 MV](../3d-gen-trellis2-mv-visualbruno.md) |
| `Highpoly`, `Highpoly-Multiview` | Pick a `3d-gen-*` graph, inspect its coarse GLB, then optionally use `3d-refine-*`. Treat cleanup and low-poly conversion as separate decisions. |
| `ImageGeneration` | Pick `text-to-image-{moss,krea2}`. |
| `ImageGenerationMossRef` | `ref-to-image-moss-snapref` |
| `ImageEdit` | Pick `image-edit-{qwen,ph3}`. |
| `VideoGeneration` | `video-gen-minimaxh3`, text-only and reference-image presets in one graph. |

## Pixal3D and VecShape

For an old job, copy only the relevant commented section from [models.txt](../../models.txt) into a private list. Uncomment the section header and required URL lines. Leave MoGe2 disabled: supply the actual horizontal FOV in the native graph. For VecShape, also copy and uncomment the pinned Mstafa-awad entry from [nodes.txt](../../nodes.txt) in a separate list. The [visualbruno fork](https://github.com/visualbruno/ComfyUI-VecShape/blob/c25106be7d94e15d83ae6cc05f7f2d3ee6e1a355/NOTICE) retains FlashVDM restrictions. Use each installer's `-List` and `-Only` with `-DryRun` first, never `-Delete` with these partial lists.

## Highpoly

After the normal node setup, install the archived Highpoly extras with `pwsh "$skill/install_nodes.ps1" -ComfyUI <ComfyUI-root> -List "$skill/workflows/deprecated/nodes.txt"`. WTiVo requires Windows; on Linux pass `--var PostProcess=none` or `--var PostProcess=fillholes` when the fill node is installed. MeshLib license terms apply to the fill operation.

## Optional legacy mesh tools (Windows WTiVo / Watertight)

Skip for the active catalog. For archived Highpoly jobs that need WTiVo on RTX 20/30/40 (requires Torch `2.8.0+cu128`), the third-party installer includes the Windows build and extra nodes beyond [workflows/deprecated/nodes.txt](nodes.txt). From the Easy-Install root:

```powershell
curl.exe -fL -o .\Add-Ons\watertightMeshes_win_installer.bat https://raw.githubusercontent.com/pixelartistry/PixelArtistry-Watertight-Meshes/5b3a0e9d2c5783ed05ba45bbcc157b9509fb267b/watertightMeshes_win_installer.bat
(Get-FileHash .\Add-Ons\watertightMeshes_win_installer.bat).Hash   # must be 276C3E13ED893264DCAC14FBEBF7407F12B40309675F0F929F35BCDF97F333F0
```

Run it without setting `MOSTAAD_LATEST` (and do not update via `Watertight` unless re-checking the commit hash).

See the [active catalog](../../samples.md) for current contracts, the [installation guide](../../install.md) for setup, and [SKILL.md](../../SKILL.md) for CLI usage.
