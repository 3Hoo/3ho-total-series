# 캐릭터 · Pixel Composer

[제작 기준](../../../../recipes/pixel/character-rig.md)에 맞춰 Pixel Composer를 선택했을 때만 사용한다. 노드명·포트는 [설치본](../README.md)에서 확인한다.

## 멀티레이어 로드와 리깅
1. **ASE 멀티레이어 코드 로드:** UI `Generate Layers` 버튼 없이 `ase = b.node("Node_ASE_File_Read", file=ase_path)` → `b.ase_layer(ase, "Torso")`로 **`out[1]` (`Content`)**에서 정위치(`Crop Output=False`) 추출한다. (`out[6]:Raw data`는 비어 있으므로 쓰지 않는다.)
2. **스켈레톤 & 브리지 본 (`GraphBuilder.armature`):**
   - `BoneSpec(bone_id, surface, head, length, angle, parent, keys)`로 뼈 트리를 선언한다.
   - 어깨·골반 분기용 구조 본은 `surface=None`으로 두어 `Node_Armature`/`Node_Armature_Pose`에만 등록하고 `Node_Armature_Bind` 슬롯은 소비하지 않는다.
   - `GraphBuilder`가 본 로컬 Transform 공식으로 rest 포즈 **0px 정렬**을 자동 계산하고 Bind 6-슬롯을 패딩하며, Stage-1 리로드 후 `Node_Armature_Pose` 동적 입력의 `attri["bone_id"]`가 생성될 때까지 폴링해 키프레임을 안전하게 기록한다.
   - `base`·`part_id`·`emit` 3채널은 **한 `.pxc` 프로젝트 안에서 동일 키프레임과 단일 애니메이션 Export(GIF) 2-pass**로 동시 추출하면 빠르고 픽셀이 100% 동기화된다(외부 예시 `examples/hd2d-vertical-slice/build_character.py`).
3. **`FrameSet` 잠금 & HD-2D 베이크:**
   - 추출한 시트를 `FrameSet.ingest_grid(base, w, h, part_id=..., emit=..., pivot=...)`로 잠그고, Aseprite 1px 교정이 필요하면 여기서 수행한다.
   - `bake_hd2d_bundle()`이 변형·교정 완료된 `part_id`/높이에서 DirectX `-Y` 노말을 계산한 뒤 외곽선과 팔레트를 얹어, 회전 시 노말 반전과 외곽선 깨짐을 원천 차단한다.
