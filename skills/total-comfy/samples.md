# Bundled workflow catalog

## 3D 형상 경로

**[하이폴리 조형](../../recipes/3d/highpoly.md)에서 생성 초벌을 선택한 경우에만 아래 생성기를 고릅니다.** 다방향 원화가 있어도 단일뷰 추론이 가능하며 정제는 선택입니다. 이미 GLB가 있다면 생성 비용 없이 검수부터 시작하세요. 표의 링크가 실제 실행할 JSON과 같은 이름의 안내서입니다. 4뷰는 정면·후면·대상 기준 좌·우입니다.

| 입력과 목적 | 한 장 | 정렬된 4뷰 |
|---|---|---|
| 빠른 초벌 · 형태 탐색 | [VecShape](workflows/3d-gen-vecshape.md) | 아래 TRELLIS.2 사용 |
| 복잡한 자유곡면 · 후면까지 지정 | [TRELLIS.2](workflows/3d-gen-trellis2-visualbruno.md) | [TRELLIS.2 4뷰](workflows/3d-gen-trellis2-mv-visualbruno.md) |
| 치수·체결·가동 구조 | Blender 직접·절차 조형 | 같은 파츠를 여러 방향에서 대조 |
| **선택 정제** · GLB + 참조 이미지 | [Direct3D-V3 1024](workflows/3d-refine-direct3d-v3-visualbruno.md) | [Direct3D-V3 4뷰 1024](workflows/3d-refine-direct3d-v3-visualbruno-mv.md) |

[입력 정리·초벌 채택·정제 비교](../../recipes/3d/reference-pack.md#초벌과-정제-비교) · [2×2 시트 분리](workflows/image-split-multiview-2x2.md) · [3D 실행 예시](references/shape-examples.md)

### 호환 경로와 대안

| 선택 조건 | 사용할 경로 |
|---|---|
| Linux 등에서 정제 확장이 없거나 빠른 비교가 필요함 | 내장 Direct3D-V3 [한 장](workflows/3d-refine-direct3d-v3.md) / [4뷰](workflows/3d-refine-direct3d-v3-mv.md). 기본은 1536까지이므로 1024는 각 안내서의 `--set` 사용 |
| TRELLIS.2 후처리 전 형상이나 기존 설정을 비교함 | 기존 [한 장](workflows/3d-gen-trellis2.md) / [4뷰](workflows/3d-gen-trellis2-mv.md). 같은 노드 패키지가 필요하며 샘플러도 다릅니다. |
| 두께·실루엣이 부족해 다른 생성기가 필요함 | 내장 Pixal3D [한 장](workflows/3d-gen-pixal3d.md) / [4뷰](workflows/3d-gen-pixal3d-mv.md). 상용 작업은 비상업용 MoGe2 대신 실제 수평 화각을 직접 지정합니다. |
| 연구용 표면 비교 | [Hi3D](workflows/3d-refine-hi3d.md). 정면 한 장, 약관과 해당 작업의 승인을 별도로 확인합니다. |

[확장 설치](references/uv-3d.md)와 사용권을 확인하세요. VecShape는 FlashVDM 파생 코드가 없는 Mstafa-awad 구현을 사용합니다. TRELLIS.2의 MeshLib 임포트 등 의존성까지 확인하며, 호환 경로로 자동 전환하지 않습니다.

## Other workflows

Read the linked contract before running a workflow.

| Task | Workflow contracts |
|---|---|
| Humanoid anime portrait → draft hair cards (static and hair-only rigged GLB) | [HairDeck](workflows/3d-hair-hairdeck.md), opt-in setup |
| Mesh → quad layout | [SQuadGen](workflows/3d-retopo-squadgen.md), for clean single-part meshes; no UVs |
| UV'd mesh + reference → PBR textures | [UltraTex](workflows/3d-texture-ultratex.md), ten-view bake; `auto` / `sheet` / `premade` |
| Mesh → skeleton and skinning | [SkinTokens](workflows/3d-rig-skintokens.md) |
| Research only, not for production: video + rigged mesh → motion | [MoCapAnything V2](workflows/3d-animate-mocapanything.md) |
| Text → image | [MOSS](workflows/text-to-image-moss.md) · [Krea2](workflows/text-to-image-krea2.md) |
| Character references → new image | [MOSS SnapRef](workflows/ref-to-image-moss-snapref.md) |
| Image → edited image | [Qwen](workflows/image-edit-qwen.md) · [P-H3](workflows/image-edit-ph3.md) |
| Generate or clean up pixel art | [MOSS + pixel-art LoRA](workflows/pixel-art-moss.md), with SpriteFusion or Pixel Unfaker cleanup |
| Text or image references → video with audio | [MiniMax H3](workflows/video-gen-minimaxh3.md): `ref_count=0` for text only, `1`–`9` for image references |
| Finished video → FPS conversion and upscale | [Video postprocess](workflows/video-postprocess.md): RIFE, SeedVR2 or RTX VSR, audio kept |
| Free RAM/VRAM between workflows | [Clear memory](workflows/system-clear-memory.md) |

[Validation](references/validation.md) distinguishes compilation, server prompt acceptance and actual generation. The [deprecated archive](workflows/deprecated/README.md) is for existing graphs and migration only.
