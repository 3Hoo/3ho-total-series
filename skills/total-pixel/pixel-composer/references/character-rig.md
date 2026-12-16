# 캐릭터: 3-트랙 애니메이션 · 리깅 · HD-2D 보정

Pixel Composer는 캐릭터 원화를 처음부터 그리지 않는다.
- **원본:** 유저가 Aseprite로 직접 그리거나, 선택적으로 ComfyUI `pixel-art-moss`로 1× 정지 초안을 뽑아 Aseprite에서 다듬는다.
- **실전 HITL 게이트:** 캐릭터는 **1× 정지 베이스 및 파츠 레이어 분할 직후** 1회 사용자 확인을 받은 뒤 애니메이션·HD-2D 베이크로 넘어간다.

## 3-트랙 애니메이션 라우팅 (모두 동일 `FrameSet`으로 합류)
| 트랙 | 적용 조건 | 제작 경로 |
|---|---|---|
| **C1 (`rig_bake`)** | `≥ 32×48`, 관절 회전 `≤ ±35°` (Idle, Walk, Run 등) | Aseprite **Lineless** 파츠 분리(가려진 뒷면 채움) → PC `GraphBuilder.armature()` 1× 포즈 굽기 → 필요 시 Aseprite 1px 발 접지·눈 교정 → `FrameSet` 잠금 → 스타일·HD-2D 노말 일괄 베이크 |
| **C2 (`drawn` FBF)** | `< 32×48` 소형 도트(예: `16×16`~`32×32`), 큰 원근 단축, 망토·베기 스미어, 방향 전환(C1 조건 외 기본 트랙) | Aseprite에서 Lineless 키포즈/FBF 작화 → `FrameSet` 잠금 → 스타일(외곽선·팔레트)·HD-2D 노말 일괄 베이크 |
| **C3 (`3d_gbuffer`)** | 회전 무기, 기계·메카, 강체 보스 파츠 | PC `Node_3D_Mesh_*` + 정사영 `Node_3D_Camera` → `FrameSet` 합류 → 스타일·HD-2D 번들 |

## 추가로 물어볼 것
- **원본 `.aseprite`와 방향:** 캔버스 크기(프로젝트 크기와 일치), 바라보는 방향(비대칭 장비·광원이 있으면 좌우 반전 금지), 발밑 피벗.
- **파츠 레이어 구성:** `Leg_B`, `Arm_B`, `Torso`, `Leg_F`, `Head`, `Arm_F`, `Sword`, `Emissive_*` 등 **Lineless** 레이어와 가려진 영역이 준비되었는지. 나뉘어 있지 않으면 에이전트가 임의 마스크로 찢지 않고 Aseprite에서 정리·확인한다.
- **동작과 스타일:** 클립 종류·프레임 수·fps·루프 여부, 외곽선 모드(`selective`/`tinted`/`black`/`lineless`), 팔레트, 동적 광원 반응 강도.

## 1. 코드-퍼스트 리깅 (✅ 실기 검증 완료)
1. **ASE 멀티레이어 코드 로드:** UI `Generate Layers` 버튼 없이 `ase = b.node("Node_ASE_File_Read", file=ase_path)` → `b.ase_layer(ase, "Torso")`로 **`out[1]` (`Content`)**에서 정위치(`Crop Output=False`) 추출한다. (`out[6]:Raw data`는 비어 있으므로 쓰지 않는다.)
2. **스켈레톤 & 브리지 본 (`GraphBuilder.armature`):**
   - `BoneSpec(bone_id, surface, head, length, angle, parent, keys)`로 뼈 트리를 선언한다.
   - 어깨·골반 분기용 구조 본은 `surface=None`으로 두어 `Node_Armature`/`Node_Armature_Pose`에만 등록하고 `Node_Armature_Bind` 슬롯은 소비하지 않는다.
   - `GraphBuilder`가 본 로컬 Transform 공식으로 rest 포즈 **0px 정렬**을 자동 계산하고 Bind 6-슬롯을 패딩하며, Stage-1 리로드 후 `Node_Armature_Pose` 동적 입력의 `attri["bone_id"]`가 생성될 때까지 폴링해 키프레임을 안전하게 기록한다.
   - `base`·`part_id`·`emit` 3채널은 **한 `.pxc` 프로젝트 안에서 동일 키프레임과 단일 애니메이션 Export(GIF) 2-pass**로 동시 추출하면 빠르고 픽셀이 100% 동기화된다(`examples/hd2d-vertical-slice/build_character.py`).
3. **`FrameSet` 잠금 & HD-2D 베이크:**
   - 추출한 시트를 `FrameSet.ingest_grid(base, w, h, part_id=..., emit=..., pivot=...)`로 잠그고, Aseprite 1px 교정이 필요하면 여기서 수행한다.
   - `bake_hd2d_bundle()`이 변형·교정 완료된 `part_id`/높이에서 DirectX `-Y` 노말을 계산한 뒤 외곽선과 팔레트를 얹어, 회전 시 노말 반전과 외곽선 깨짐을 원천 차단한다.

## 2. 애니메이션·HD-2D 검수
- `check_hd2d(manifest)` + `check_sheet(albedo, "pixel", frame_w=cell_w, frame_h=cell_h, frames=N, max_colors=...)`.
- 눈 검사(`review_sheet.py --resample nearest`): 1× 루프 연속성, 발 접지·미끄러짐, `Normal_DX` 파츠 경계 클램프, `Mask_RGB` 외곽선 수광 차단, 360° 광원 프리뷰의 명암 방향을 확인한다.
