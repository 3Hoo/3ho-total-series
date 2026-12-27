# Verification, Visual Critique Loop & Unreal Export Gates

[COMMON.md §1](../../COMMON.md#1-유연한-작업-및-시각-점검-원칙-강제-체커-지양)의 시각 점검 위계(`L1→L4`, 2-Strike 레이어 승격)를 3D 에셋에 적용할 때 참고하는 체크리스트와 UE 5.8→UE6 익스포트 가이드입니다.

> **권장 점검 순서**: 수치 QA(`qa_check.py`) 결과만으로 실루엣·재질 문제를 덮지 않도록, 필요 시 **맵 Sanity 점검(선택) → `L1~L3` 시각 확인 & 일괄 수정 → `L4` 수치 QA & 익스포트** 순으로 살펴보는 것을 권장합니다. 강제 통과 의례나 최소 결함 개수는 요구하지 않습니다.

---

## 1. 3D Domain Critique Card

| 항목 | 3D 파이프라인 구체 기준 |
| :--- | :--- |
| **① 증거 시트 (1장/패스, `≤ 1024px`)** | `shared/review_sheet.py`로 `[Ref \| Model]` 3Q + Ortho(Front/Side) + **Grayscale 명도(Luma 통계) + 4×4 비례 그리드** 생성. 가동/캐릭터는 5~6프레임 모션 스트립(`--strip`), 아니메 캐릭터는 Face Close-up + 360° 라이트 회전 스트립 병행. |
| **② Pre-VLM 자동 Sanity (`--profile`)** | `shared/review_sheet.py --check-pbr-maps --profile <프로파일>`:<br>• `pbr-prop` / `char-realistic`: Normal·AO·Roughness·BaseColor(실사 캐릭터 선택 `--thickness`) 필수 검증<br>• `env-trim`: 타일링 Normal·Roughness·BaseColor 검증(고유 AO 선택)<br>• `char-anime`: BaseColor 필수 + 선택 `--ilm`/`--sdf` 검증(얼굴 Custom Normal·SDF에서 Normal/AO 오탐 방지) |
| **③ `L1` 실루엣·비례 (Blocker)** | 주/보조 매싱, 파츠 크기 비례(자물쇠·밴드·사지·두께), 네거티브 스페이스, 3Q/Ortho 실루엣 일치. |
| **④ `L2` 명도·재질 가독성 (Blocker)** | Grayscale 명도 위계, 금속/비금속 Roughness 대비, Normal/AO/Curvature 음영 가시성(단색·플라스틱 금지). |
| **⑤ `L3` 모션·기구 개연성 (Blocker)** | 힌지·관절 결합 개연성, 인씬 ROM, [구동 방식별 간섭 검사](kinematic-clearance.md)에서 명시한 허용 쌍 외 관통 0건, `animation-12-law` 아크·오버슈트·여운. |
| **⑥ `L4` 기술 위생·예산** | `qa_check.py --profile game`, `mesh_stats.py` tri/슬롯/텍셀 예산, `scale=(1,1,1)`, UV0, `Non-Color`, 2단 익스포트, `UBX_`/`PHYS_`. |
| **⑦ P2 무시선** | 게임 카메라 기준 `< 2px` 또는 BBox `< 2%` 미세 편차(예: 1~2mm 볼트/걸쇠 미세 스침, 0.0001m 리깅 오차) → 자동 `IGNORE`. |

---

### 반사로 코너 노멀 확인하기

넓은 면에 물결이 생기거나 베벨 반사가 꺾이면 납품 재질과 분리한 사본에서 확인한다. 중립 백색, **Metallic 1 · Roughness 0**으로 두고 노멀맵·범프·코팅·발광을 끈다. 밝은 띠와 어두운 띠가 구분되는 환경을 반사시키고 카메라·노출은 고정한 채 환경만 천천히 돌린다. 같은 형상·삼각화에서 기본, 가중, 직접 지정한 코너 노멀을 대조한다.

- 직교 카메라와 먼 환경에서 **평면**은 한 방향을 균일하게 반사한다. **원통 옆면**은 같은 모선(축과 평행한 선)을 따라 반사가 일정하다. **구면**에서는 반사선이 중심과 외곽 사이에서 부드럽게 휜다. 의도한 날과 베벨 경계는 연속 면과 구분한다.
- 원근 시점이나 주변 물체의 반사를 노멀 결함으로 오인하지 않는다. 노멀로 외곽선의 각짐은 사라지지 않는다. 마지막에는 납품본의 원래 재질과 게임 카메라로 돌아가 엔진에서 반사와 노멀맵을 다시 본다.

## 2. 권장 점검 흐름 및 보조 스크립트 레퍼런스

### A. Pre-VLM 맵 Sanity (선택 보조 · 트랙별 프로파일 지정)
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
- 출력 픽셀 사실만 근거로 `L1~L3`에서 눈에 띄는 개선 포인트를 아래 형식으로 정리해 한 번에 수정하면 효율적입니다:
  `[L1~L4] [위치/프레임] Observed: <픽셀 사실> | Target: <레퍼런스/스펙 사실> | Root Fix: <원인 수정>`
- **배치 수정**: 확인된 `L1~L3` 이슈를 한 번의 리빌드로 묶어 수정한 뒤 다시 비교합니다. 같은 문제가 2회 연속 개선되지 않으면 파라미터 미세조정을 멈추고 상위 레이어(셰이더→베이크→메시 구조→툴 전환)로 승격합니다.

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

1. **익스포트**: 교환용 GLB와 엔진용 파일을 구분한다. 엔진에 FBX를 썼어도 GLB를 따로 확인한다. 엔진 전용 표현을 정지 상태로 대체했다면 비교할 자세와 제외한 기능을 적는다.
2. **1단 — Blender 빈 씬 재임포트**: 실제로 넘길 파일을 열어 실척·삼각형·파츠·피벗 계층과 필요한 슬롯·UV를 대조한다. 리그가 있으면 아마추어 스케일 `1.0`, 단일 `root`, 본 수와 액션 범위도 확인한다.
   - 선택 도구 `blender-interchange-qa`를 사용할 때는 `AGENT_SKILLS_DIR`을 `blender-skills`의 상위 폴더로 설정한다. `$glb`에는 이번에 내보낸 파일의 절대 경로를 지정한다. 이전 결과로 대체하지 않는다.
   - 예시는 UV·재질·텍스처(이미지)를 검사한다. 무텍스처 메시라면 `textures`를 빼고, 세 항목이 모두 불필요하면 `--require`와 그 인자를 생략한다.

     ```powershell
     python "$env:AGENT_SKILLS_DIR/blender-skills/blender-core/scripts/run_in_blender.py" --tool check_export --require-pass -- --file "$glb" --require uv materials textures
     ```

   - `ok`는 도구 실행 성공, `pass`는 검사 기준 충족을 뜻한다. 종료 코드 0과 `pass: true`를 확인한다. 필요하면 `--dimensions`(XYZ, m), `--max-tris`, `--names`로 목표를 지정한다. 이미지나 액션의 존재만으로 맵 연결·피벗·동작 일치를 판정하지 않는다.
3. **2단 — 언리얼 엔진 실임포트**: cm BBox, 탄젠트 노멀맵 Green 채널(OpenGL→DirectX), 데이터 텍스처 `sRGB = False` 및 압축 타입(`TC_Masks`/`TC_Normalmap`/`TC_Grayscale`), 중립 라이트 + 실제 게임 카메라/Sequencer 캡처로 최종 보고.
   - **가동 에셋은 움직임의 크기도 검증한다.** 정지 상태의 치수가 맞아도 별도 임포트한 FBX 애니메이션의 이동량은 다를 수 있다. 엔진에서 평가한 관절 이동 거리(cm)와 회전 각도를 원본과 비교한다.

### UE에서 같은 구도로 전후 비교하기

카메라·광원·노출·해상도·동작 시점을 고정한다. 편집기 타임라인이 움직여도 실제 메시가 정지할 수 있다. 가동부의 월드 변환이나 본 위치가 의도한 시점에 바뀌는지 별도로 기록한다. 프레임별 평가와 연속 재생은 구분한다.

선택 도구 [ue_capture.py](../../shared/ue_capture.py)는 Unreal Editor Python에서 전용 `SceneCaptureComponent2D`를 받아 LDR PNG를 저장한다. 전용 컴포넌트는 촬영할 월드에 준비하고, PIE라면 에디터 월드가 아닌 게임 월드에서 가져온다. 아래 예시는 엔진 틱과 연동된 비동기 실행 환경(UE 5.9 MCP `execute_python`에서 검증)이 필요하다. 일반 동기식 콘솔에 그대로 붙여 넣지 않는다. `skills/shared`를 모듈 경로에 추가하고 `component`와 출력 폴더의 절대 경로 `out`(`pathlib.Path`)을 준비한다.

```python
from ue_capture import capture_png

with capture_png(component, 1080, 810) as save:
    await save(out / "view.png", samples=3)
```

여러 시점은 같은 블록 안에서 자세 평가를 마칠 때마다 새 파일명으로 저장한다. `samples`는 한 자세에서 반복 촬영하는 횟수이며 프레임 수나 평균 횟수가 아니다. 도구는 기존 렌더 타깃이나 PNG를 덮어쓰지 않는다. 블록 종료 시 임시 타깃을 해제하고 변경한 캡처 설정을 복원한다. 카메라 배치·임시 액터 제거·PIE 종료는 호출자 책임이다.
