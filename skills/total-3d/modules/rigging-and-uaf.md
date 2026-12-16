# Rigging, Modular Control Rig & Animation Recipes (`TA-Animator`)

하드서피스/유기체 에셋의 블렌더 리깅 구속조건 구성, 인씬 가동 범위(ROM) 검증, 그리고 **UE 5.8 → UE6 이관 대비 `Modular Control Rig` (`RigVM`) + `UAF`** 솔버 및 Sequencer 베이킹 방법론이다. (에셋 유형별 기본 바인딩 라우팅은 **[SKILL.md](../SKILL.md)** 참조)

---

## 1. 블렌더 리깅 구속 및 인씬 ROM(가동 범위) 검증

1. **강체 기구학 구속 vs. 유기체 웨이트 양자화**:
   - 강체 파츠는 회전 피벗 본에 `100%` 단일 웨이트(또는 Bone Parent)로 바인딩하고, 다리 체인은 `IK`, 유압 피스톤의 배럴과 로드는 서로의 피벗 소켓을 바라보는 **양방향 `DAMPED_TRACK` (`<bone>_aim` 비변형 헬퍼 본)**으로 구속한다. 관절을 가로지르는 유연한 케이블/호스만 경로를 따라 스무스스텝 웨이트를 부여한다.
   - 유기체 메시 위에 부착된 견갑·벨트 버클·건틀릿 등 휘어지면 안 되는 장신구 파츠는 스무스 스키닝 후 단일 본에 `100% Rigid`로 웨이트를 양자화(Quantize)한다.
2. **원본 블렌더 씬 내 ROM 검증 vs 익스포트 라운드트립 구분**:
   - glTF/FBX로 익스포트하면 Blender의 `IK`, `DAMPED_TRACK`, `LIMIT_ROTATION` 구속조건이 모두 제거된다.
   - 따라서 **구속조건·피스톤 추적·극단 ROM 포즈 검증(`crouch`, `leg_lift`, `arms_max`)**은 반드시 **원본 `.blend` 씬 내부**에서 수행해 장갑판 왜곡·피스톤 축 이탈·버텍스 스파이크·사탕봉지 비틀림·커프스 관통이 없는지 확인한다.
   - 별도로 익스포트 직후의 **파일 데이터 무결성(본/메시/액션 수, 스케일 1.0, 단일 `root` 본)**은 [verification-gate.md](verification-gate.md) §5의 2단 라운드트립 검증으로 확인한다.
3. **Blender → Unreal 스켈레톤 및 익스포트 계약**:
   - **단일 `root` 본 규약**: 원점 `(0, 0, 0)`에 무웨이트 `root` 본을 두고, FBX 익스포트 시 Blender Armature 오브젝트 자체가 여분 루트 본으로 꽂히지 않게 `blender-export-pipelines`의 `unreal_skeletal` 프리셋을 사용한다.
   - **Root Motion vs In-Place**: 클립별 목적에 따라 루트 이동을 `root` 본에 베이크할지 제자리 루프로 둘지 사전에 고정한다.
   - **부착 소켓 & 충돌**: 무기·장비 부착 지점은 `SOCKET_<Name>` 규약으로 정의하고, 스켈레탈 히트박스·래그돌·바운즈는 UE `PhysicsAsset`(`PHYS_`)로 구성한다.
   - **전 프레임 Clash 게이트**: `blender-animation` (`bake_action.py`)으로 게임 본에 베이크하기 전, `scripts/clash_check.py`로 전 액션 타 본 파츠 간 신규 교차가 0인지 검증한다([kinematic-clearance.md](kinematic-clearance.md) §2).

---

## 2. 절차적 `Modular Control Rig` (`RigVM`) 솔버 설계 방법론

모든 절차적 보정은 Scene Graph Entity에 부착 가능한 **`Modular Control Rig`**의 `Forward Solve` 내에서 입력 애니메이션 포즈 위에 Additive로 작동하며, 각 기능은 서브그래프/함수로 분리하고 `Alpha` (`0.0` = 바이패스) 및 튜닝 변수를 외부에 노출한다.
- **Unreal MCP 그래프 생성 순서**: 반드시 **`1. 노드 생성 → 2. 핀 와이어링 → 3. 변수 노출`** 순서로 실행하며, 각 단계 직후 그래프 상태를 쿼리해 핀 연결을 확인한다.

| 절차적 보정 기능 | `RigVM` 솔버 구성 방법론 |
| :--- | :--- |
| **A. 상단 장애물 회피 숙이기**<br>(Overhead Ducking) | • 상단 트레이스로 부족 유격이 감지되면 전방 숙임 각도(Pitch)를 척추 체인(`spine`)에 차등 분배(상부 척추 비중 확대)하고, 머리는 전방 시선을 유지하도록 역방향 보정한다.<br>• 상체 숙임만으로 부족할 경우 `Full Body IK`의 골반(Pelvis) 이펙터 높이를 함께 낮춘다. |
| **B. 피격 충격 및 탄성 복원**<br>(Directional Hit Impulse) | • 정규화된 피격 방향(`HitDir`)과 강도(`HitStrength`)를 입력받아 상부 척추와 머리를 피격 반대 방향으로 기울인 뒤, `Spring Interp` 노드로 탄성 복원한다.<br>• 무기·표면별 강도와 감쇠비는 `DataAsset` / `Chooser`에서 주입한다. |
| **C. 경사면 발 접지**<br>(Foot IK / Placement) | • 양발 본에서 지면으로 하향 트레이스해 발 이펙터 높이와 발목 회전 법선을 지면에 맞춘다.<br>• 다리가 과신전(Hyper-extension)되지 않도록 **골반(Pelvis) Z 오프셋은 두 발의 수직 오프셋 중 더 낮은 값(`min(offset_L, offset_R)`)**만큼 내린다. |
| **D. 유압 피스톤 및 2차 물리 체인**<br>(Pistons & Secondary Chains) | • **유압 피스톤**: `piston_barrel` 본과 `piston_rod` 본 사이에 서로의 피벗 소켓을 향하는 양방향 `Aim (LookAt)` 노드를 배치한다.<br>• **꼬리 / 머리카락 / 매달린 장비**: `Verlet` 또는 `Spring` 노드로 본 체인을 구동하고 강성(`Stiffness`)과 감쇠(`Damping`) 변수를 노출한다. |

---

## 3. 모션 레퍼런스 독해, Sequencer 키잉 및 `AnimSequence` 베이킹

실시간 런타임 상태에 의존하지 않는 고정 모션(공격 몽타주, 기본 보행 루프, 상자 개폐, 컷신)은 독립된 `AnimSequence` (`AS_<Asset>_<Motion>`) 에셋으로 베이크한다.

1. **비인간형·특수 모션용 영상 레퍼런스 독해 ("Read, not Tracked")**:
   - **적용 대상**: 모캡 데이터가 없거나 리타겟팅이 깨지기 쉬운 **거대 메카, 다족·비인간형 크리처, 비행체, 특수 기믹**에 한해 사용한다. (표준 인간형 Biped는 실사 레퍼런스·표준 모캡 또는 `comfyui-workflows` `3DAnimating`을 우선 사용.)
   - **절차**:
     1. 완성 모델(또는 블록아웃 조립본)을 중립 각도로 렌더해 `comfyui-workflows` `video-gen-minimaxh3` (MiniMax H3 ref2va)에 넣고 목표 움직임(예: `"기린이나 왜가리처럼 느리고 묵직한 보행"`)으로 짧은 클립을 생성한다.
     2. `ffmpeg`로 프레임 스트립을 추출해 **자동 트래킹하지 않고 타이밍과 리듬만 판독**한다: 발 들림·착지 순서(Gait Phase), 접지/체공 비율(Duty Cycle), 무게중심 하강·반동 프레임, 2차 지연.
     3. **환각 필터링 가드레일**: I2V 영상은 강체를 고무처럼 휘거나 발을 미끄러뜨리는 환각이 흔하므로, 관절 각도나 실루엣을 그대로 베끼지 말고 **리듬·타이밍·체중 이동 위상만 추출**해 아래 키 포즈 설계에 반영한다.
2. **베이킹 절차**:
   - `LevelSequence`에 스켈레탈 메시와 Control Rig를 등록하고 **animation-12-law** (`$env:AGENT_SKILLS_DIR/animation-12-law/SKILL.md`)의 동작 척추(`정지 -> 예비동작 -> 급가속 -> 오버슈트 -> 급정지 -> 지연된 여운`)에 따라 **`키 포즈(Key Poses) → 브레이크다운(Breakdowns) → 스플라인 탄젠트(Spline Tangents)`** 순서로 키를 잡는다.
   - `AnimSequence`로 베이크한 뒤 타격/발동 프레임에 맞춰 `AnimNotify` (`AN_`, `ANS_`) 또는 VFX 트리거 태그를 등록한다.
3. **UE 5.x Python 베이킹 안전 수칙**:
   - **월드 트랜스폼 API 사용 필수**: UE 5.x Python에서 Control Rig 컨트롤의 로컬 트랜스폼을 직접 조작하면 `"Control Rig Wrong Type"` 에러가 발생할 수 있으므로 **월드 공간(World Transform) API**를 사용한다.
   - **프레임 단위 일관성 및 정합성 확인**: 키 삽입 시 내부 틱 해상도(Tick Resolution)와 디스플레이 프레임 속도를 혼용하지 않는다. 배치 키 삽입 직후 시퀀스를 강제 평가(Force Evaluate)하고, 베이크된 `AnimSequence`의 본 월드 트랜스폼이 라이브 Control Rig 평가 포즈와 일치하는지 검증한다.
4. **TODO (검증 대기) — `SkinTokens` + 3D 렌더 기반 I2V + `MoCapAnything V2` Custom Rig 자동 추출 루트**:
   - **목적**: 모캡 데이터가 없는 **비인간형 크리처·다족/날개/꼬리 체형·연성 가동 프롭** 및 특수 연출 초안에 대해, 기존 `"Read, not Tracked"` 수동 키잉 외에 `comfyui-workflows`의 `[3d-rig-skintokens.json] → [3D Rest 렌더 기반 I2V] → [3d-animate-mocapanything.json]` 직접 회전 추출(`video2pose2rot` → `.bvh` / `.glb`) 경로를 E2E 실측·검증한다.
   - **제외 범위**: 강체 메카·경첩 프롭은 기존 `100% Rigid` 피벗 키잉을 유지하고, 표준 2족 인간형(`Biped`) 기본 로코모션은 표준 모캡을 우선 사용한다.
   - **검증 시 준수할 기술 계약**:
     - **`SkinTokens` (`3d-rig-skintokens.json`)**: 비리깅(Unrigged) 신규 메시 오토리깅 시 `use_skeleton=false`, `use_transfer=true`, `use_postprocess=true`로 실행한다. 2족 인간형(`Biped`)에만 `bone_names="ue5"`/`"mixamo"`를 쓰고, **비인간형 크리처·프롭은 반드시 `bone_names="articulated"`**를 사용한다(`"ue5"` 리네이머는 2족 보행 트리를 가정해 날개·꼬리·다족 본 이름을 오분류하며, 후속 `MoCapAnything V2`의 `T5-base` 관절명 임베딩까지 왜곡함).
     - **I2V 레퍼런스 일치 (`video-gen-minimaxh3.json` 등)**: 2D 컨셉 원화 대신 **리깅된 3D 에셋 자체의 `25°~40°` 3/4 Rest 렌더(단색 배경, 고정 삼각대 카메라, 전신 여백, `≤301프레임`)**를 첫 프레임으로 넣어 `MoCapAnything V2`의 Rest `DINOv2` 레퍼런스와 비례·외형을 일치시킨다.
     - **`MoCapAnything V2` (`3d-animate-mocapanything.json`)**: 방사/좌우 대칭 체형의 정면 추론 반전을 막기 위해 정면 벡터(`front`, 예: glTF 기준 `"0,0,1"`)를 명시 입력하고, `BiRefNet` 알파 매팅 경로로 상용 라이선스(`MIT`)를 유지한다.
     - **정식 승격 전 통과 게이트**: 추출된 모션에 대한 헤드리스 Blender 후처리(지면 접지 고정·Foot-lock, 쿼터니언 떨림 필터링, 루프 구간 Slerp 블렌딩)를 구현하고, `scripts/clash_check.py` 기준 전 프레임 충돌 `0`건을 실측해야 한다.
