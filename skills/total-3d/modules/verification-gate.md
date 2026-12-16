# Verification, Visual Critique Loop & Unreal Export Gates

[COMMON.md §0](../../COMMON.md#0-실행-자율성완주-vs-hitl-및-자체-시각-비평-루프)의 공용 시각 비평 루프(`L1→L4`, Max 3 Pass, 2%/2px 무시선, 2-Strike 승격)를 3D 에셋에 적용하는 **3D Domain Critique Card** 및 UE 5.8→UE6 익스포트 검증 규약이다.

> **순서 엄수**: 수치 QA(`qa_check.py`)를 먼저 돌려 "PASS" 프라이밍에 빠진 채 플라스틱·비례 붕괴 결과물을 통과시키지 않는다. 반드시 **Pre-VLM 맵 Sanity(트랙 프로파일 지정) → `L1~L3` 시각 비평 & Pass 2 일괄 수정 → `L4` 수치 QA & 익스포트** 순서를 따른다.

---

## 1. 3D Domain Critique Card

| 항목 | 3D 파이프라인 구체 기준 |
| :--- | :--- |
| **① 증거 시트 (1장/패스, `≤ 1024px`)** | `shared/review_sheet.py`로 `[Ref \| Model]` 3Q + Ortho(Front/Side) + **Grayscale 명도(Luma 통계) + 4×4 비례 그리드** 생성. 가동/캐릭터는 5~6프레임 모션 스트립(`--strip`), 아니메 캐릭터는 Face Close-up + 360° 라이트 회전 스트립 병행. |
| **② Pre-VLM 자동 Sanity (`--profile`)** | `shared/review_sheet.py --check-pbr-maps --profile <프로파일>`:<br>• `pbr-prop` / `char-realistic`: Normal·AO·Roughness·BaseColor(실사 캐릭터 선택 `--thickness`) 필수 검증<br>• `env-trim`: 타일링 Normal·Roughness·BaseColor 검증(고유 AO 선택)<br>• `char-anime`: BaseColor 필수 + 선택 `--ilm`/`--sdf` 검증(얼굴 Custom Normal·SDF에서 Normal/AO 오탐 방지) |
| **③ `L1` 실루엣·비례 (Blocker)** | 주/보조 매싱, 파츠 크기 비례(자물쇠·밴드·사지·두께), 네거티브 스페이스, 3Q/Ortho 실루엣 일치. |
| **④ `L2` 명도·재질 가독성 (Blocker)** | Grayscale 명도 위계, 금속/비금속 Roughness 대비, Normal/AO/Curvature 음영 가시성(단색·플라스틱 금지). |
| **⑤ `L3` 모션·기구 개연성 (Blocker)** | 힌지·관절 결합 개연성, 인씬 ROM, `scripts/clash_check.py` 명백한 관통 = 0, `animation-12-law` 아크·오버슈트·여운. |
| **⑥ `L4` 기술 위생·예산** | `qa_check.py --profile game`, `mesh_stats.py` tri/슬롯/텍셀 예산, `scale=(1,1,1)`, UV0, `Non-Color`, 2단 익스포트, `UBX_`/`PHYS_`. |
| **⑦ P2 무시선** | 게임 카메라 기준 `< 2px` 또는 BBox `< 2%` 미세 편차(예: 1~2mm 볼트/걸쇠 미세 스침, 0.0001m 리깅 오차) → 자동 `IGNORE`. |

---

## 2. 실행 절차 (Pass 1 → Pass 2 일괄 배치 수정 → Pass 3 조건부)

### A. Pre-VLM 맵 Sanity (0.2초 자동 차단 · 트랙별 프로파일 지정)
```powershell
# prop-item / mecha-vehicle (기본 pbr-prop)
uv run --no-project --with pillow --with numpy python "skills/shared/review_sheet.py" `
  --check-pbr-maps --profile pbr-prop --normal textures/T_Asset_N.png --orm textures/T_Asset_ORM.png --basecolor textures/T_Asset_BC.png

# environment (Trim/Tileable)
uv run --no-project --with pillow --with numpy python "skills/shared/review_sheet.py" `
  --check-pbr-maps --profile env-trim --normal textures/T_Trim_N.png --roughness textures/T_Trim_R.png --basecolor textures/T_Trim_BC.png

# character-anime (NPR — 얼굴 Custom Normal + Face SDF)
uv run --no-project --with pillow --with numpy python "skills/shared/review_sheet.py" `
  --check-pbr-maps --profile char-anime --basecolor textures/T_Char_BC.png --ilm textures/T_Char_ILM.png --sdf textures/T_Face_SDF.png
```

### B. 복합 진단 시트 생성 & Pass 1 최소 3결함 판독
```powershell
uv run --no-project --with pillow --with numpy python "skills/shared/review_sheet.py" `
  --pair "3Q:concept/main.png:review/pass1_3q.png" `
  --pair "Front:concept/ref_front.png:review/pass1_front.png" `
  --grayscale --grid --max-width 1024 --out review/compare_pass1.png
```
- 출력 픽셀 사실만 근거로(코드 의도 인용 금지) **`L1~L3`에서 최소 3건**을 Delta Tuple로 적는다:
  `[L1~L4] [위치/프레임] Observed: <픽셀 사실> | Target: <레퍼런스/스펙 사실> | Root Fix: <원인 수정>`
- **Pass 2 (필수 배치 수정)**: 도출된 모든 `L1~L3` 결함을 1회 리빌드로 일괄 수정(직접 모델링은 비례·두께·누락 기구·`HP_bake_only`·재질 톤 보강, AI 파츠는 실루엣 보정/재시드) → `compare_pass2.png` 재생성으로 해소 확인.
- **Pass 3 (조건부)**: Pass 2 후에도 Blocker가 남았을 때만 1회 추가. 동일 결함 2회 정체 시 파라미터 조정을 멈추고 상위 레이어(셰이더→베이크→메시 구조→툴 전환)로 승격한다.

### C. `L4` 수치 QA (외부 스킬 직접 호출)
1. `$env:AGENT_SKILLS_DIR/blender-skills/blender-asset-qa/scripts/qa_check.py -- --objects <오브젝트들> --profile game` → 치명 `errors` 수정(가동 링 3mm 유격 등 의도된 경고만 사유 명시).
2. `$env:AGENT_SKILLS_DIR/blender-skills/blender-game-optimization/scripts/mesh_stats.py`로 삼각형 수·머티리얼 슬롯·본 수·텍스처 해상도 예산 확인.
3. 실물 `ob.dimensions`, `scale == (1, 1, 1)`, `.001` 오염 및 메시-본 이름 충돌 부재 확인.

---

## 3. 조립 단계 정합 & 이종 파츠 룩뎁 캘리브레이션

1. **총 예산 & 접합 정합**: 조립본 전체 삼각형 수·머티리얼 슬롯 예산 준수, 기준 원점·접합 소켓 직경·`owner`/`mate` 소유권 일치 확인.
2. **이종 파츠 룩뎁 캘리브레이션**: AI 텍스처(`UltraTex`) 유기체 파츠와 Blender 베이크·절차적 하드서피스 파츠를 합칠 때 중립 HDRI 아래에서 함께 렌더해 **BaseColor 명도/채도 대역과 Roughness 평균값**이 튀지 않도록 맞춘다.
3. **웨더링 경계 유지**: 텍스처 베이킹 단계에서 `BaseColor`에 과도한 웨더링을 고정 굽지 않고 UE `Substrate` 절차적 웨더링에 넘긴다([baking-pbr.md](baking-pbr.md) §3-C).

---

## 4. 언리얼 엔진 충돌체, Bounds & LOD/Nanite 규약

- **정적 메시 (`SM_`) 충돌체**: Blender에서 UE 공식 프리픽스로 단순 볼록 충돌 메시를 함께 작성해 익스포트(`UBX_`, `UCP_`, `USP_`, `UCX_<MeshName>_##`, 오목 금지)하고 UE `Player Collision` 뷰모드로 확인.
- **스켈레탈 메시 (`SK_`) 충돌체**: UE **`PhysicsAsset` (`PHYS_`)** 캡슐/박스로 히트박스·래그돌·바운즈 구성.
- **Bounds & 컬링**: 극단 애니메이션 동작 시 절두체 컬링 방지용 `PhysicsAsset` 바운즈 / `BoundsScale` 확인.
- **Nanite vs LOD 분기**: 정적 불투명(`SM_`) → Nanite 가능 / 스켈레탈 변형·`Masked`·반투명·WPO 과다 파츠 → LOD 체인(`LOD0~LOD3`).

---

## 5. 2단 익스포트 라운드트립 검증 (Export Round-Trip)

> **구분 필수**: 리깅 구속조건(`IK`, `DAMPED_TRACK`)과 ROM 검증은 **원본 `.blend` 씬 내부**에서 수행한다([rigging-and-uaf.md](rigging-and-uaf.md) §1). 아래는 **익스포트 파일의 데이터 무결성** 검증이다.

1. **익스포트 실행**: `$env:AGENT_SKILLS_DIR/blender-skills/blender-export-pipelines/scripts/export_asset.py` (`--preset unreal` 또는 `unreal_skeletal`, 필요 시 `gltf` 병행).
2. **1단 — Blender 빈 씬 재임포트**: 전체 치수·아마추어 스케일 `1.0` 유지, 메시·트라이·머티리얼 슬롯·UV0, 스켈레탈 단일 `root` 본·본 수·액션 프레임 범위 일치 확인.
3. **2단 — 언리얼 엔진 실임포트**: cm BBox, 탄젠트 노멀맵 Green 채널(OpenGL→DirectX), 데이터 텍스처 `sRGB = False` 및 압축 타입(`TC_Masks`/`TC_Normalmap`/`TC_Grayscale`), 중립 라이트 + 실제 게임 카메라/Sequencer 캡처로 최종 보고.
   - **가동 에셋은 움직임의 크기도 검증한다.** 정지 상태의 치수가 맞아도 별도 임포트한 FBX 애니메이션의 이동량은 다를 수 있다. 엔진에서 평가한 관절 이동 거리(cm)와 회전 각도를 원본과 비교한다.
