# Bundled workflow catalog

## 3D 형상 경로

**초벌은 한 경로만 고릅니다. 정제는 선택입니다.** 이미 GLB가 있다면 생성 비용 없이 검수부터 시작하세요. 표의 링크가 실제 실행할 JSON과 같은 이름의 안내서입니다. 4뷰는 정면·후면·대상 기준 좌·우입니다.

| 입력과 목적 | 한 장 | 정렬된 4뷰 |
|---|---|---|
| 빠른 초벌 · 형태 탐색 | [VecShape](workflows/3d-gen-vecshape.md) | 아래 TRELLIS.2 사용 |
| 복잡한 자유곡면 · 후면까지 지정 | [TRELLIS.2](workflows/3d-gen-trellis2-visualbruno.md) | [TRELLIS.2 4뷰](workflows/3d-gen-trellis2-mv-visualbruno.md) |
| 치수·체결·가동 구조 | Blender 직접·절차 조형 | 같은 파츠를 여러 방향에서 대조 |
| **선택 정제** · GLB + 참조 이미지 | [Direct3D-V3 1024](workflows/3d-refine-direct3d-v3-visualbruno.md) | [Direct3D-V3 4뷰 1024](workflows/3d-refine-direct3d-v3-visualbruno-mv.md) |

### 초벌을 채택할 때

1. **입력 정리.** 파츠 하나를 같은 자세·스케일로 준비합니다. [2×2 시트 분리](workflows/image-split-multiview-2x2.md) 후 좌우와 비대칭 장식을 확인합니다. 뷰가 불일치하면 한 장을 쓰거나 직접 조형하세요. 투명 배경이면 알파를 확인하고 `RemoveBackground=false`, 불투명 배경이면 `true`를 지정합니다.
2. **크게 틀리면 초벌로 돌아갑니다.** 정면·측면·후면에서 실루엣, 두께, 열린 구멍, 접합부를 확인합니다. 잘못된 비례나 붙어 버린 파츠는 정제로 해결하지 않습니다. 손잡이·소켓처럼 의도한 빈 공간은 자동 구멍 메움 전후를 비교하세요.
3. **게임 시점에서 부족한 디테일만 정제합니다.** 생성 메시, Blender 직접 조형, 외부 GLB 모두 같은 입력입니다. 원본을 보존하고 정제할 파츠 사본만 정렬합니다. Blender에서 정면 **−Y**, 위 **+Z**로 맞춘 뒤 glTF의 `+Y Up`으로 내보내면 정제 입력의 정면 **+Z**, 위 **+Y**가 됩니다. 변환된 GLB를 다시 회전하지 마세요. 참조 이미지와 자세를 맞추고 내부 이중벽·의도하지 않은 구멍을 점검하세요.
4. **결과를 비교해 하나만 넘깁니다.** 16 GB에서는 512 → 1024를 먼저 저장하고 1536은 필요할 때 별도 실행합니다. 같은 크기와 카메라에서 원본보다 좋아졌는지, 감면하거나 베이크해도 효과가 남는지 확인하세요. 치수·소켓은 원본으로 유지하고 게임용 위상·UV·재질은 [total-3d](../total-3d/SKILL.md)에서 처리합니다.

### 실행 예시

[설치](install.md) 후 저장소 루트에서 실행합니다. A와 B는 대안입니다. C는 A·B 없이도 실행할 수 있습니다. 각 실행 전에 선택한 JSON을 `--check-nodes`로 확인하세요.

```powershell
$run = 'skills/total-comfy/run_workflow.py'

# A. 투명 PNG 한 장 → 초벌. SageAttention과 diso 대신 SDPA와 CPU 마칭 큐브를 사용합니다.
uv run --no-project --python 3.13 $run 3d-gen-vecshape.json --var "image=front.png" --var RemoveBackground=false --set 7.inputs.decoder_attention=sdpa --set 9.inputs.marching_cubes=cpu --out ./output/coarse

# B. 투명 PNG 네 장 → 초벌
$views = @('--var','front=front.png','--var','back=back.png','--var','left=left.png','--var','right=right.png')
uv run --no-project --python 3.13 $run 3d-gen-trellis2-mv-visualbruno.json @views --var RemoveBackground=false --out ./output/coarse

# C. 직접 조형하거나 검수한 GLB + 투명 PNG → 별도 정제본
uv run --no-project --python 3.13 $run 3d-refine-direct3d-v3-visualbruno.json --var "MeshPath=3d/part.glb" --var "image=front.png" --var RemoveBackground=false --var resolution=1024 --var SavePath=3d/part_detail --out ./output/refined
```

C의 GLB는 서버 `input/3d/part.glb`에 먼저 둡니다. 로컬 GLB는 자동 업로드되지 않습니다. 같은 서버에서 생성한 결과를 그대로 쓰려면 실제 파일명으로 `--var "MeshPath=3d/part_00001.glb [output]"`을 지정하세요. 4뷰 정제는 C에서 파일명을 `3d-refine-direct3d-v3-visualbruno-mv.json`으로 바꾸고 `--var "image=front.png"` 대신 B의 `@views`를 사용합니다.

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
