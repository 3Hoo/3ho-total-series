# Verification, Visual Critique Loop & Unreal Export Gates

[공용 검증 루프](../../total/SKILL.md#정량-검증과-수정-루프)를 3D에 적용한다. 각 파츠를 단독으로 표시해 해당 파츠의 각도별 제작용 원화와 대조한다. 조립본의 사각형 크롭은 다른 파츠·배경·가림을 포함하므로 독립 검수 근거가 아니다. [사용자 확인](../../total/SKILL.md#캐릭터와-프롭의-필수-사용자-확인) 후 조립본은 전체 제작용 원화에 대해 같은 방식으로 검수한다. 방향별로 무채색 메시 → 알파 적용 외곽 → 최종 렌더를 구별해 측정한다.

> 각 단계에서 원본 크기의 오차 지도·수치와 게임 시점의 인상을 함께 확인한다. 허용 오차를 벗어나면 원인 단계에서 고치고 다시 측정한다. 맵 검사와 기술 QA는 원화 대조와 별개다.

---

## 1. 3D Domain Critique Card

| 항목 | 3D 파이프라인 구체 기준 |
| :--- | :--- |
| **① 증거 시트 (1장/패스, `≤ 1024px`)** | `shared/review_sheet.py`로 `[Ref \| Model]` 3Q + Ortho(Front/Side) + **Grayscale 명도(Luma 통계) + 4×4 비례 그리드** 생성. 가동/캐릭터는 5~6프레임 모션 스트립(`--strip`), 아니메 캐릭터는 Face Close-up + 360° 라이트 회전 스트립 병행. |
| **② Pre-VLM 자동 Sanity (선택, `--profile`)** | `shared/review_sheet.py --check-pbr-maps --profile <프로파일>`:<br>• `pbr-prop` / `char-realistic`: Normal·AO·Roughness·BaseColor(실사 캐릭터 선택 `--thickness`) 점검<br>• `env-trim`: 타일링 Normal·Roughness·BaseColor 검증(고유 AO 선택)<br>• `char-anime`: BaseColor + 선택 `--ilm`/`--sdf` 검증(얼굴 Custom Normal·SDF에서 Normal/AO 오탐 방지) |
| **③ `L1` 실루엣·비례 (Blocker)** | 주/보조 매싱, 파츠 크기 비례(자물쇠·밴드·사지·두께), 네거티브 스페이스, 3Q/Ortho 실루엣 일치. |
| **④ `L2` 명도·재질 가독성 (Blocker)** | Grayscale 명도 위계, 금속/비금속 Roughness 대비, Normal/AO/Curvature 음영 가시성(단색·플라스틱 금지). |
| **⑤ `L3` 모션·기구 개연성 (Blocker)** | 힌지·관절 결합 개연성, 인씬 ROM, [구동 방식별 간섭 검사](../../../recipes/3d/kinematic-clearance.md)에서 명시한 허용 쌍 외 관통 0건, `animation-12-law` 아크·오버슈트·여운. |
| **⑥ `L4` 기술 위생·예산** | tri/슬롯/텍셀 예산, `scale=(1,1,1)`, UV0, `Non-Color`, 빈 씬 재임포트. UE 적용 요청 시 2단 임포트와 `UBX_`/`PHYS_`도 확인한다. 수단은 §2의 QA 도구 또는 동등한 검사로 선택한다. |
| **⑦ 허용 오차** | 주 시점과 근접 뷰, 보호 부위별 허용값을 먼저 정한다. 전체에서 작은 차이라도 접점·얼굴·데칼의 퇴행을 자동으로 무시하지 않는다. |

---

### 반사로 코너 노멀 확인하기

넓은 면에 물결이 생기거나 베벨 반사가 꺾이면 납품 재질과 분리한 사본에서 확인한다. 중립 백색, **Metallic 1 · Roughness 0**으로 두고 노멀맵·범프·코팅·발광을 끈다. 밝은 띠와 어두운 띠가 구분되는 환경을 반사시키고 카메라·노출은 고정한 채 환경만 천천히 돌린다. 같은 형상·삼각화에서 기본, 가중, 직접 지정한 코너 노멀을 대조한다.

- 직교 카메라와 먼 환경에서 **평면**은 한 방향을 균일하게 반사한다. **원통 옆면**은 같은 모선(축과 평행한 선)을 따라 반사가 일정하다. **구면**에서는 반사선이 중심과 외곽 사이에서 부드럽게 휜다. 의도한 날과 베벨 경계는 연속 면과 구분한다.
- 원근 시점이나 주변 물체의 반사를 노멀 결함으로 오인하지 않는다. 노멀로 외곽선의 각짐은 사라지지 않는다. 마지막에는 납품본의 원래 재질과 게임 카메라로 돌아가 엔진에서 반사와 노멀맵을 다시 본다.

## 2. 권장 점검 흐름 및 보조 스크립트 레퍼런스

### A. Pre-VLM 맵 Sanity (선택 보조 · 트랙별 프로파일 지정)

맵 검사는 [파츠별 제작표](../../total/SKILL.md#파츠별-제작표)의 검수를 대신하지 않는다. [저폴리 손맵](../../../recipes/3d/lowpoly-handpainted.md)은 [total-lowpoly](../../../packages/total-lowpoly/README.md) 검사 결과와 실제 화면을 대조한다. `char-anime` 통과만으로 알파 컷아웃·최근접 필터·텍셀 밀도가 보존됐다고 판단하지 않는다.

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

### B. 원본 좌표의 정량 대조와 설명용 시트

[OpenCV 비교 예시](../../total/SKILL.md#고정-시점-비교-도구)로 원본 해상도에서 전체와 부위별 마스크를 대조한다. 같은 카메라의 정면·측면뿐 아니라 사선에서 이중 투영·접합 틈·두상 왜곡을 확인한다. 기준이 없는 뷰는 추정이라고 밝힌다. 배경에서 추출한 매트는 원본 위에 겹쳐 얇은 경계와 구멍을 확인한다. 원근 사선과 직교 렌더처럼 투영이 다르면 대응점으로 카메라를 먼저 정합하고 고정한다. 정합하지 못한 뷰는 참고용으로만 쓴다. 아래 축소본은 차이를 설명할 때 쓴다.

```powershell
uv run --no-project --with pillow --with numpy python "skills/shared/review_sheet.py" `
  --pair "3Q:concept/main.png:review/pass1_3q.png" `
  --pair "Front:concept/ref_front.png:review/pass1_front.png" `
  --grayscale --grid --max-width 1024 --out review/compare_pass1.png
```
- 원화와 후보의 차이 및 [텍스트·화면 주석](../../total/SKILL.md#사람의-피드백)을 원인 수정과 연결한다.
  `[L1~L4] 버전·뷰·프레임·영역 | 목표·허용값 | 측정 전후 | 원인과 변경 | 보호 영역 재검증`
- **배치 수정**: 확인된 `L1~L3` 이슈를 한 번의 리빌드로 묶어 수정한 뒤 다시 비교합니다. 같은 조절로 개선이 정체되면 원인을 다시 짚고 셰이더·베이크·작화·메시 구조 또는 도구를 바꿔 대표 부위에서 대조합니다.

### C. `L4` 수치 QA

- 외부 스킬은 선택 사항이다. [환경 확인](../../shared/probe_env.py) 후 실제 작업 세션에서 `AGENT_SKILLS_DIR` 아래 도구 파일과 읽기 권한을 확인한다. 격리 환경에서 접근할 수 없으면 프로젝트의 Blender 검사 코드로 대체하고 빠진 항목을 미검증으로 남긴다. 검수 자체를 생략하지 않는다.
- 헤드리스 실행은 `blender -b --factory-startup --python-exit-code 1 --python verify.py`처럼 종료 코드 옵션을 스크립트 **앞에** 둔다. 코드 0과 이번 실행의 출력·검사 결과를 모두 확인한다. Cycles는 해당 프로세스에서 엔진 지정이 되는지 먼저 확인한다. Blender 5.2의 Material·World는 `node_tree`를 사용하고 폐기 예정인 `use_nodes`에 의존하지 않는다.
- 편집본과 재임포트본을 같은 조건에서 **서로 직접** 비교한다. 각자 원화와 비교한 수치가 같아도 두 결과가 같은 것은 아니다. 별도로 출력 파일의 재질 연결·알파·샘플러를 읽는다.

외부 도구를 쓰는 경우:
1. `$env:AGENT_SKILLS_DIR/blender-skills/blender-asset-qa/scripts/qa_check.py -- --objects <오브젝트들> --profile game` → 치명 `errors` 수정(가동 링 3mm 유격 등 의도된 경고만 사유 명시).
2. `$env:AGENT_SKILLS_DIR/blender-skills/blender-game-optimization/scripts/mesh_stats.py`로 삼각형 수·머티리얼 슬롯·본 수·텍스처 해상도 예산 확인.
3. 실물 `ob.dimensions`, `scale == (1, 1, 1)`, `.001` 오염 및 메시-본 이름 충돌 부재 확인.

---

## 3. 조립 단계 정합 & 이종 파츠 룩뎁 캘리브레이션

1. **총 예산 & 접합 정합**: 조립본 전체 삼각형 수·머티리얼 슬롯 예산 준수, 기준 원점·접합 소켓 직경·`owner`/`mate` 소유권 일치 확인.
   - [접합 의도](../../../recipes/3d/kinematic-clearance.md#접합부-설계)마다 단면·사선·게임 거리에서 체결부, 의도한 겹침과 간격, 반사선 연속성을 확인한다.
   - **교차 0은 부착 증거가 아니다.** 연결 성분별 지지점과 실제 간격을 재고, 절차 배치의 극값과 가동 전후에도 대조한다.
2. **이종 파츠 룩뎁 캘리브레이션**: AI 텍스처(`UltraTex`) 유기체 파츠와 Blender 베이크·절차적 하드서피스 파츠를 합칠 때 중립 HDRI 아래에서 함께 렌더해 **BaseColor 명도/채도 대역과 Roughness 평균값**이 튀지 않도록 맞춘다.
3. **웨더링 경계 유지**: 텍스처 베이킹 단계에서 `BaseColor`에 과도한 웨더링을 고정 굽지 않고 UE `Substrate` 절차적 웨더링에 넘긴다([baking-pbr.md](../../../recipes/3d/baking-pbr.md) §3-C).

---

## 4. 언리얼 엔진 충돌체, Bounds & LOD/Nanite 규약

엔진 적용이 납품 범위에 있을 때만 확인한다. 파일 납품만 요청했다면 §5의 빈 씬 재임포트까지 확인하고 엔진 적용은 범위 밖으로 표시한다.

- **정적 메시 (`SM_`) 충돌체**: Blender에서 UE 공식 프리픽스로 단순 볼록 충돌 메시를 함께 작성해 익스포트(`UBX_`, `UCP_`, `USP_`, `UCX_<MeshName>_##`, 오목 금지)하고 UE `Player Collision` 뷰모드로 확인.
- **스켈레탈 메시 (`SK_`) 충돌체**: UE **`PhysicsAsset` (`PHYS_`)** 캡슐/박스로 히트박스·래그돌·바운즈 구성.
- **Bounds & 컬링**: 극단 애니메이션 동작 시 절두체 컬링 방지용 `PhysicsAsset` 바운즈 / `BoundsScale` 확인.
- **Nanite vs LOD 분기**: 정적 불투명(`SM_`) → Nanite 가능 / 스켈레탈 변형·`Masked`·반투명·WPO 과다 파츠 → LOD 체인(`LOD0~LOD3`).

---

## 5. 2단 익스포트 라운드트립 검증 (Export Round-Trip)

> **구분 필수**: 리깅 구속조건(`IK`, `DAMPED_TRACK`)과 ROM 검증은 **원본 `.blend` 씬 내부**에서 수행한다([rigging-and-uaf.md](../../../recipes/3d/rigging-and-uaf.md) §1). 아래는 **익스포트 파일의 데이터 무결성** 검증이다.

1. **익스포트**: 교환용 GLB와 엔진용 파일을 구분한다. 엔진에 FBX를 썼어도 GLB를 따로 확인한다. 엔진 전용 표현을 정지 상태로 대체했다면 비교할 자세와 제외한 기능을 적는다.
2. **1단 — Blender 빈 씬 재임포트**: 실제로 넘길 파일을 열어 실척·삼각형·파츠·피벗 계층과 필요한 슬롯·UV를 대조한다. 리그가 있으면 아마추어 스케일 `1.0`, 단일 `root`, 본 수와 액션 범위도 확인한다.
   - 선택 도구 `blender-interchange-qa`를 사용할 때는 `AGENT_SKILLS_DIR`을 `blender-skills`의 상위 폴더로 설정한다. `$glb`에는 이번에 내보낸 파일의 절대 경로를 지정한다. 이전 결과로 대체하지 않는다.
   - 예시는 UV·재질·텍스처(이미지)를 검사한다. 무텍스처 메시라면 `textures`를 빼고, 세 항목이 모두 불필요하면 `--require`와 그 인자를 생략한다.

     ```powershell
     python "$env:AGENT_SKILLS_DIR/blender-skills/blender-core/scripts/run_in_blender.py" --tool check_export --require-pass -- --file "$glb" --require uv materials textures
     ```

   - `ok`는 도구 실행 성공, `pass`는 검사 기준 충족을 뜻한다. 종료 코드 0과 `pass: true`를 확인한다. 필요하면 `--dimensions`(XYZ, m), `--max-tris`, `--names`로 목표를 지정한다. 이미지나 액션의 존재만으로 맵 연결·피벗·동작 일치를 판정하지 않는다.
3. **2단 — 언리얼 엔진 실임포트(엔진 적용 요청 시)**: cm BBox, 탄젠트 노멀맵 Green 채널(OpenGL→DirectX), 데이터 텍스처 `sRGB = False` 및 압축 타입(`TC_Masks`/`TC_Normalmap`/`TC_Grayscale`), 중립 라이트 + 실제 게임 카메라/Sequencer 캡처로 최종 보고.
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
