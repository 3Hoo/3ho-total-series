# Deprecated workflows

These graphs retain their original IDs and settings for old jobs. They are not offered in the active catalog or installed by `install_workflows.ps1`. A saved bare name can still resolve to the archived graph; an explicit path must point to this directory. Do not rename an archived job to an active workflow without checking `--list-vars`, `--set` paths, output IDs and input-image conventions.

| Archived graph | Active route |
|---|---|
| `Highpoly`, `Highpoly-Multiview` | Pick a `3d-gen-*` graph, inspect its coarse GLB, then optionally use `3d-refine-*`. Treat cleanup and low-poly conversion as separate decisions. |
| `ImageGeneration` | Pick `text-to-image-{moss,krea2}`. |
| `ImageGenerationMossRef` | `ref-to-image-moss-snapref` |
| `ImageEdit` | Pick `image-edit-{qwen,ph3}`. |
| `VideoGeneration` | `video-gen-minimaxh3`, text-only and reference-image presets in one graph. |

After the normal node setup, install the archived Highpoly extras with `pwsh "$skill/install_nodes.ps1" -ComfyUI <ComfyUI-root> -List "$skill/workflows/deprecated/nodes.txt"`. WTiVo requires Windows; on Linux pass `--var PostProcess=none` or `--var PostProcess=fillholes` when the fill node is installed. MeshLib license terms apply to the fill operation.

## Optional legacy mesh tools (Windows WTiVo / Watertight)

Skip for the active catalog. For archived Highpoly jobs that need WTiVo on RTX 20/30/40 (requires Torch `2.8.0+cu128`), the third-party installer includes the Windows build and extra nodes beyond [workflows/deprecated/nodes.txt](nodes.txt). From the Easy-Install root:

```powershell
curl.exe -fL -o .\Add-Ons\watertightMeshes_win_installer.bat https://raw.githubusercontent.com/pixelartistry/PixelArtistry-Watertight-Meshes/5b3a0e9d2c5783ed05ba45bbcc157b9509fb267b/watertightMeshes_win_installer.bat
(Get-FileHash .\Add-Ons\watertightMeshes_win_installer.bat).Hash   # must be 276C3E13ED893264DCAC14FBEBF7407F12B40309675F0F929F35BCDF97F333F0
```

Run it without setting `MOSTAAD_LATEST` (and do not update via `Watertight` unless re-checking the commit hash).

See the [active catalog](../../samples.md) for current contracts, the [installation guide](../../install.md) for setup, and [SKILL.md](../../SKILL.md) for CLI usage.
