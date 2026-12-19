# Bundled workflow catalog

Read the linked contract before running a workflow. The file name describes the task and, when it affects inputs or dependencies, the model and variant. `-mv` means four-view generation or refinement. Pick generation and refinement independently.

| Task | Workflow contracts |
|---|---|
| Image → coarse geometry | TRELLIS.2 [single](workflows/3d-gen-trellis2.md) / [four views](workflows/3d-gen-trellis2-mv.md) · Pixal3D [single](workflows/3d-gen-pixal3d.md) / [four views](workflows/3d-gen-pixal3d-mv.md) · [VecShape single](workflows/3d-gen-vecshape.md) |
| Humanoid anime portrait → draft hair cards (static and hair-only rigged GLB) | [HairDeck](workflows/3d-hair-hairdeck.md), opt-in setup |
| Coarse geometry + reference → refined geometry | [Hi3D](workflows/3d-refine-hi3d.md) · Direct3D-V3 [single](workflows/3d-refine-direct3d-v3.md) / [four views](workflows/3d-refine-direct3d-v3-mv.md) |
| Mesh → quad layout | [SQuadGen](workflows/3d-retopo-squadgen.md), for clean single-part meshes; no UVs |
| UV'd mesh + reference → PBR textures | [UltraTex](workflows/3d-texture-ultratex.md), ten-view bake; `auto` / `sheet` / `premade` |
| Mesh → skeleton and skinning | [SkinTokens](workflows/3d-rig-skintokens.md) |
| Research only, not for production: video + rigged mesh → motion | [MoCapAnything V2](workflows/3d-animate-mocapanything.md) |
| Text → image | [MOSS](workflows/text-to-image-moss.md) · [Krea2](workflows/text-to-image-krea2.md) |
| Character references → new image | [MOSS SnapRef](workflows/ref-to-image-moss-snapref.md) |
| Image → edited image | [Qwen](workflows/image-edit-qwen.md) · [P-H3](workflows/image-edit-ph3.md) |
| 2×2 sheet → four images | [Split four views](workflows/image-split-multiview-2x2.md), no generation or upscale |
| Generate or clean up pixel art | [MOSS + pixel-art LoRA](workflows/pixel-art-moss.md), with SpriteFusion or Pixel Unfaker cleanup |
| Text or image references → video with audio | [MiniMax H3](workflows/video-gen-minimaxh3.md): `ref_count=0` for text only, `1`–`9` for image references |
| Finished video → FPS conversion and upscale | [Video postprocess](workflows/video-postprocess.md): RIFE, SeedVR2 or RTX VSR, audio kept |
| Free RAM/VRAM between workflows | [Clear memory](workflows/system-clear-memory.md) |

[Validation](references/validation.md) distinguishes compilation, server prompt acceptance and actual generation. The [deprecated archive](workflows/deprecated/README.md) is for existing graphs and migration only.
