# TotalMotion — 구현 계획

> 상태: in-progress | 최종 갱신: 2026-12-19 | [기획](functional-spec.md) · [로드맵 T12 기반 · T8 제작 · T15 게임 통합](../total-series-roadmap/implementation-spec.md)

## 접근
TotalMotion은 제작 도구부터 게임 런타임까지의 동작 데이터와 검증을 맡는다. **무엇을 제작하는가**와 **게임에서 어떻게 재생하는가**를 분리한다. 현재는 GLB 입력·클립 검증·게임 설정의 인계, FK·사지 IK, 본 대응표와 동명 계층 간 리타겟을 제공한다. SOMA 모델 실행 진단과 전신 생성·UE 재생을 구분한다.

## 기준 코드 지도
- [Body 본 계약](../../../research/legacy-models/total-body/total_body/contracts.py): 54본 부모 계층을 정의한다. 조립본의 추가 본은 별도 보존한다.
- [모션 선택](../total-series-roadmap/3d-pipeline-flow.md): 카드 7에서 구간·레이어별로 제작 방법을 조합한다.
- [클립 검사](../../../packages/total-motion/total_motion/clip.py)와 [출처 검사](../../../packages/total-motion/total_motion/provenance.py)는 승인된 동작과 계보를 확인한다. [게임 인계](../../../packages/total-motion/total_motion/handoff.py)는 시간·본 제어와 영상 용도를 검증한다.
- [공용 GLB 모션 로더](../../../packages/total-core/src/motion.rs)는 스킨의 본 순서를 유지하고 부모·자식 관절 간 변환을 평가한다. [가져오기](../../../packages/total-motion/total_motion/import_glb.py)는 출처 검사를 거쳐 파생 클립 후보를 만든다.
- [공용 기구학](../../../packages/total-core/src/kinematics.rs)은 원본 본 순서를 유지하고 부모부터 계산한다. [모션 API](../../../packages/total-motion/total_motion/kinematics.py)는 승인된 입력과 각 프레임의 손발 목표를 검증한다. [대응표](../../../packages/total-motion/total_motion/correspondence.py)는 실제 기준 자세가 있는 경우만 회전 보정을 구한다.

## 건드릴 곳
| 파일·모듈 | 변경 | 근거 |
|---|---|---|
| `packages/total-core/` | GLB 장면·스킨 선택 및 채널별 동작 평가 | AC-11 기존 동작 재사용 |
| `packages/total-motion/` | 클립·사용권·추론·방향별 프로파일 | AC-11 생성·리타겟 |
| 같은 모듈의 테스트·Blender/UE 스크립트 (예정) | 적용·왕복·충돌·재생 검증과 제작 경로 대조 | AC-11 생성·리타겟, AC-07 모션 제작 |
| UE 인계·검증 도구 (예정) | 프로파일·레이어 설정·게임 시나리오를 UE 기능에 연결 | AC-14 게임 조합 |

### 입출력 계약
기존 동작 검사: `total-motion validate --clip clip.json --catalog approved.json` 또는 `--clip` 대신 `--request job.json`. 승인 목록은 작업 요청과 분리한다. [공통 클립 계약](tasks/T1.md) 참조.

기존 GLB 동작 가져오기: `total-motion import-glb --mesh rig.glb --catalog approved.json --out candidate`. [T3 GLB 스켈레톤·애니메이션](tasks/T3.md)의 선택 조건에 따라 `clip.json`과 `report.json`을 새 폴더에 만든다. 가져오기 자체가 파생 클립의 승인은 아니다.

### 게임 인계 계약
`total-motion handoff --clip clip.json --plan plan.json --catalog approved.json --out result`로 발행하고 `--out result` 대신 `--check result/handoff.json`으로 대조한다. [게임 설정 예시와 제약](tasks/T2.md)을 참고한다. 클립은 수정하지 않는다. 다음 표의 파일 검사를 넘어서는 궤적 변환·리타이밍·UE 적용은 후속 작업이다.

| 전달 항목 | 규칙 | UE 대조 대상 |
|---|---|---|
| 이동 주체·기준 좌표 | 현재: 구간별 단일 주체와 Mover 구간의 루트 고정을 검사한다. 후속: 골반(Hips)의 수평 이동·회전을 루트로 옮기거나 제자리 동작에서 분리한다. 기존 루트 이동은 중복 추출하지 않고 상대 운동·수직 연출을 보존한다. | 원본·루트·캡슐의 월드 궤적과 구간 경계 |
| 접지·가중치·이벤트·워프 구간 | 현재: 승인 클립의 시간축에 묶어 유효성을 검사한다. 후속: 시간 보정 시 함께 변환하고 고정 타격 시각을 재검사한다. | AnimSequence 커브·Notify·Notify State, 워프 구간과 목표 바인딩 |
| 레이어와 본 제어 | Base·Override·Additive, 가산 기준 자세, 본 마스크·우선순위와 가중치 출처를 명시한다. 충돌하는 제어권은 묵시적으로 더하지 않는다. | 스켈레톤 마스크·레이어 설정과 최종 포즈 |
| 출처와 용도 | 생성·촬영 영상의 출처와 사용 범위를 확인한다. 목표·참고 링크와 실제 추출·변환 원본을 구별한다. 파생 영상은 원본까지 같은 요청 용도의 승인을 확인한다. 추출 관계를 단순 참고로 낮춰 승인 검사를 피할 수 없다. | Canvas 원본·결과 비교와 승인 계보 |

### 자세 평가와 대응표
`total-motion fk`로 월드 자세를 확인하고 `map`으로 명시적 프로파일의 양방향 본 대응을 검사한다. `ik`는 월드 목표와 굽힘 기준점을 받아 손발의 월드 방향을 유지하는 파생 클립을 생성한다. [T4 명령과 파일 계약](tasks/T4.md)을 따른다. 접지 재계산과 물리 반응은 포함하지 않는다.

### 체형 간 리타겟 명령
[동작 전환](../../../packages/total-motion/total_motion/retarget.py)은 `total-motion retarget --clip source.json --counterpart target.json --anchor pelvis --catalog approved.json --out candidate`로 실행한다. 두 번째 클립에서는 기준 자세와 계층만 사용한다. 결과의 접지 표식은 실제 접촉을 보장하지 않는다. [명령과 모델 진단](tasks/T5.md) 참조.

### 포즈 연결과 후속 변환
[포즈 연결](../../../packages/total-motion/total_motion/inbetween.py)은 `total-motion inbetween --request keys.json --catalog approved.json --model-dir soma --out generated`으로 실행한다. [입력 조건과 검수](tasks/T6.md)를 확인한다. SOMA는 중간 표현이고 결과는 원래 리그의 새 클립이다. 추론 환경은 선택 설치이며 GLB 재사용에는 필요하지 않다.

일반 이종 리그의 양방향 변환과 편집 원본·교환 파일·검수 스트립 내보내기는 후속이다.

### 클립과 모델의 좌표·시간 기준
- 클립은 소스 형식·버전, 본 계층과 기준 자세, 시간축, 로컬 단위 쿼터니언(xyzw), 루트 포함 모든 본의 부모 기준 이동(m), 접지와 추가 채널을 담는다. 검증 보고서에 승인 계보와 입력 파일·승인 목록·본 계층·기준 자세·시간축·동작별 SHA-256을 기록한다. 모델 Y-up, 정준 Z-up/−Y 정면, UE cm·축 변환은 각 경계에서 한 번만 한다.
- [MotionBricks SOMA 모델](https://github.com/NVlabs/motionbricks/blob/main/docs/soma_model.md)은 30 Hz, [관절 목록](https://github.com/NVlabs/motionbricks/blob/main/motionbricks/assets/onnx/soma/soma_n1.json)은 Hips부터 30개다. [GEM-X Motion](https://github.com/NVlabs/GEM-X/blob/main/docs/DEMO.md)은 `gem_motion_predictions_v1`의 전역 SOMA 파라미터를 사용한다. 2D 관측점 수를 출력 본 수로 간주하거나 별도 GEM 스켈레톤을 추측하지 않는다.

### 1단계 생성·이종 리그 검증 순서
승인된 상대 리그의 기준 자세와 본 계층을 대조해 실제 리타겟을 검증한다. 다음 중 모델 검증·추론은 생성 분기에만 필요하다. 기존 클립의 리타겟·UE 재생은 가중치 없이 진행한다.

1. **추론 전 사용권 검사**. [공식 라이선스 구분](https://github.com/NVlabs/motionbricks#license)에 따라 Apache-2.0 코드, NVIDIA Open Model Agreement 대상 SOMA 가중치, 평가용 BONES 샘플을 분리한다. 승인된 모델 버전·해시와 자체 제작 또는 허용된 입력 계보를 대조한다. 출처 불명·해시 불일치·샘플 및 파생 클립은 이름을 바꿔도 거부한다. 자동 다운로드·약관 동의·체크포인트 재배포는 없다.
   - [FP32 후보의 공식 Git LFS 포인터](https://github.com/NVlabs/motionbricks/blob/54fc563aeaaf819a753d72cc9fdc6713989cdd43/motionbricks/assets/onnx/soma/mmm_v6_soma_fp32.onnx)는 757,864,273바이트, SHA-256 `856419dc72aeb14e591eebf4dd0ea05734a2506ddb00bcd39dd6dac2ad60f4fb`다. 대조값은 사용 승인을 대신하지 않는다. 검증한 환경과 범위는 [실행 진단](tasks/T5.md)에 기록한다.
2. 출처·해시·약관 검증 후 로컬 FP32 ONNX와 ONNX Runtime을 격리해 연결한다. [Runtime API](https://github.com/NVlabs/motionbricks/blob/main/docs/runtime_api.md)의 과거 4포즈와 목표 1~4포즈를 받고, [ONNX 경계 처리](https://github.com/NVlabs/motionbricks/blob/main/docs/onnx_inference.md)에 따라 양 끝 경계 프레임 제거·끝점 보정·월드 배치 복원을 수행한다. 생성 길이를 임의로 고정하지 않는다. 추론 실패 시 보간으로 대체하지 않는다.
3. [TotalBody 기준 계층](../../../research/legacy-models/total-body/total_body/contracts.py)의 `UE5_HUMANOID_PARENTS`와 실제 스킨을 대조한다. 프로파일은 기준 자세 차이, pelvis와 이동 root 분리, 척추·목·좌우 팔다리 체인, 손발 IK 목표, 축·본 길이 보정과 미대응 채널 정책을 가진다. 무웨이트 단일 root, 단위 스케일, 목 심 `neck_01` 고정, 18채널 표정·눈·헤어를 보존한다.
4. SOMA-X↔54본과 GEM-X의 SOMA 표현↔54본을 각각 양방향으로 평가한다. 직접 표현할 수 없는 손가락·턱·눈 등의 원본 채널과 변환 잔차는 별도 데이터로 보존한다. 동일 출처·시간축·프로파일인 왕복에서만 복원하고 편집된 공통 체인을 원본으로 덮지 않는다. 별도 데이터 없이 30관절만으로 54본 무손실 복원을 주장하지 않는다.
5. 같은 프로파일을 읽는 UE 5.9 Python 빌더로 실제 IKRig·방향별 IKRetargeter를 생성하고 UAnimSequence로 재생한다. JSON 생성과 엔진 적용을 구분한다.

### SOMA 교환과 미편집 복원
[교환 API](../../../packages/total-motion/total_motion/soma.py)의 `to-soma`는 공식 USD의 77본 계층으로 투영한다. `from-soma`는 승인된 편집을 대응 본에 전달한다. `restore-soma`는 `--preserve`로 보존한 일치하는 미편집 쌍만 원본 바이트로 복원한다. [실행 예와 제약](tasks/T7.md)을 따른다.

## 건드리지 않을 곳 (경계)
기존 산출물과 기준 계층은 변경하지 않는다. 일반 GLB는 공용 코어에서만 읽는다. 다족·기계·추가 본이 있는 리그를 54본으로 강제 변환하지 않는다. 비단위 스케일과 미지원 채널은 보존·검증 정책이 없는 한 명시적으로 거부하고 조용히 버리지 않는다.

## 2단계 제작과 3단계 게임 조합
- **제작**: 특수·과격 동작과 크리처는 VLM 키잉으로 기준 동작을 만들고 Control Rig와 보조 시뮬레이션을 더한다. [카드 7](../total-series-roadmap/3d-pipeline-flow.md)의 선택 기준을 적용한다. 목표 영상은 지정한 포즈·타격 시각·궤적을 결과 스트립과 맞추고, 참고 영상은 채택한 요소만 기록한다. 사람·에이전트 직접 키잉에는 매팅·추출기가 필요 없다. 실사 RGBMoCap은 별도 승인이 필요하다. 리그가 있으면 SkinTokens를 다시 실행하지 않는다.
- **보정**: 스트립과 동작 12원칙을 이용한 VLM 비평, 접지 고정·스무딩·루프·스타일 보정은 필요한 구간에만 적용한다. 승인되지 않은 모델이나 외부 API로 자동 전환하지 않는다.
- **게임**: UAF에서 Chooser로 재생 대상을 고르고, 충분한 동작 DB를 가진 이동은 Pose Search로 검색한다. 단발 연출은 AnimSequence·Montage를 직접 선택할 수 있다. 루트 모션의 공간 보정은 허용된 워프 구간에만 적용한다. Mover가 같은 변위를 다시 더하지 않도록 한다. Control Rig IK·물리는 목표와 구간에 따라 활성화하고 실시간 계산은 Unreal에 맡긴다.

## 리스크 / 롤백
[OQ-05 (가중치 예외)·OQ-06 (왕복 보존)](functional-spec.md)에 따라 공식 SOMA 가중치의 로컬 추론만 허용한다. 보존 파일 누락 시 무손실 복원을 선언하지 않는다. 새 에셋은 분리된 검증 경로에만 작성하고 실패 시 기존 UE 참조를 유지한다. 실패한 산출물은 연결하지 않고 이전 정상 버전을 유지한다.

## 검증 계획
- 검증 명령: `uv run --no-project --with-editable packages/total-core --with-editable packages/total-motion --with pytest pytest packages/total-motion/tests`. 금지 입력의 추론 전 차단, 잘못된 부모·좌우·단위·시간축, 첫/끝 포즈, 쿼터니언 부호 동치, 발 접지와 왕복 오차를 검사한다. 원본 보존분은 해시로, 공통 체인은 본별 각도·손발 위치·루트 궤적 최대 오차로 보고한다.
- 적격 TotalBody 단독 54본과 [전신 조립본](../../../research/legacy-models/total-body/showcase/README.md)의 기본 계층을 구분한다. 조립본은 56/62본이며 추가 본을 지우지 않는다. 새 액션에 대해 Blender에서 [clash_check.py](../../../skills/total-3d/scripts/clash_check.py) `--actions <action> --step 1 --check-same-bone --out clash.json`을 실행한다. 대상·샘플 수와 제외 쌍을 확인하고 새 충돌 0건을 요구한다. 이 도구는 메시 2개 이상을 요구하고 정지 자세의 접촉 쌍을 제외하므로 별도 전 프레임 비인접 삼각형 자기교차·관통 검사도 통과해야 한다.
- 회귀 기준: 같은 기준 자세의 왕복에서 공통 본 회전 최대 1°, 손발·루트 위치 최대 10 mm, 고정 접지 구간의 첫 접점 대비 수평 변위 최대 10 mm. 원본 보존분의 복원은 별도 검사하며 허용 오차로 원본 누락을 면제하지 않는다. 루프 지정 시 주기당 루트 변위를 제거한 뒤 경계 자세와 실제 초 간격의 속도 연속성을 검사한다. [스킨·접지 검사](tasks/T8.md)의 측정 범위를 따른다.
- **1단계**: 실생성·양방향 왕복 외에 적격 외부 리그에서 생성기 없는 재사용을 확인한다. UE 5.9 라이브 재생에서 프레임·이동·회전·스트립, 커브·이벤트·워프 구간·마스크를 원본과 대조한다. 에디터가 없으면 미검증이다.
- **2단계**: 하체 재사용 + 상체 영상 목표 기반 직접 키잉 + 기계식 장비를 합친다. 추출기 없이 완주하고 크리처는 키만 적용한 결과와 절차 제어·시뮬레이션 추가 결과를 나눠 검증한다. 출처·정면·접지·고정 이벤트·루프·전 프레임 관통과 수정 전후 스트립을 비교한다.
- **3단계**: 경사면 이동·조준·피격과 거리별 공격 → 도약 → 착지 → 이동 복귀를 UE에서 실행한다. 클립 단독·절차 단독·혼합·보정 0을 대조한다. 캡슐 변위 중복, 포즈 불연속, 이벤트 누락·중복, 관통을 확인한다. 같은 기기·캐릭터 수·LOD·경로에서 애니메이션 평가 시간(ms/프레임, 중앙값·p95)과 피크 메모리(MiB)를 측정한다. 예산 미확정 또는 실기동 증거 누락 시 통과로 보지 않는다.

## 작업 분할
<!-- task:T1:start -->
### T1: 공통 클립·출처 검사
상태: done (c8bcd1d)
- 목표: AC-11 (생성·양방향 IK)의 입력 경계와 NG-03 (허가 없는 입력 제외).
- 범위: 기존 모션의 수치·계층·시간축과 승인 계보 검증. 모델 실행 없이 Python 및 CLI로 대조한다.
- 수락: 54본 실물의 시간축과 자세 보존, API·CLI 동일 보고, 변조·미승인·금지 파생 입력 거부. 선행: 공용 코어. 사람 확인 불필요.
- plan: [공통 클립·출처 검사](tasks/T1.md)
<!-- task:T1:end -->

<!-- task:T2:start -->
### T2: 게임 인계 계약
상태: done (c8bcd1d)
- 목표: AC-11 (생성·양방향 IK)의 게임 제어 데이터 전달 경계와 AC-14 (게임 조합)의 입력 전제.
- 범위: 클립과 게임 설정 결합, 출처와 시간·본 제약, Python·CLI 인계와 재검증. 선행: T1 공통 클립·출처 검사.
- 수락: 원본 불변, 실제 54본 및 가변 계층에서 정상 경로 일치, 충돌·변조·미승인 용도 거부. 사람 확인 불필요.
- plan: [게임 인계 계약](tasks/T2.md)
<!-- task:T2:end -->

<!-- task:T3:start -->
### T3: GLB 스켈레톤·애니메이션
상태: done (c8bcd1d)
- 목표: AC-11 (생성·양방향 IK)의 기존 동작 재사용과 게임 제어 데이터 전달 준비.
- 범위: 단일 GLB 해석 경로, 선택 스킨의 본 계층·기준 자세·동작 샘플, 공통 클립으로 변환. Blender는 독립 대조와 FBX 변환을 맡는다.
- 수락: 54본 캐릭터와 6본 소품의 전 프레임 월드 자세 대조, 기존 기하 경로 회귀, 손상·오승인·무단 덮어쓰기 거부. 선행: T1 클립·T2 인계 계약. 사람 확인 불필요.
- plan: [GLB 스켈레톤·애니메이션](tasks/T3.md)
<!-- task:T3:end -->

<!-- task:T4:start -->
### T4: FK·IK와 양방향 본 대응
상태: done (c8bcd1d)
- 목표: AC-11 (생성·양방향 IK)의 전신 월드 자세 평가와 두 분절 사지 제어, 54본과 SOMA 관절의 대응 경계.
- 범위: 공용 기구학 연산과 모션 API·CLI, 선언형 대응표, 실제 기준 자세 쌍의 방향별 축 대조. 선행: T3 GLB 스켈레톤·애니메이션.
- 수락: 실물 FK와 Blender 대조, 도달 가능한 손발 목표 오차 1 mm 이내, 미대응 채널 구분과 부적격 목표 차단. 두 54본 실물과 SOMA 인터페이스 이름 30개까지이며 SOMA 실리그 리타겟은 제외한다. 사람 확인 불필요.
- plan: [FK·IK와 양방향 본 대응](tasks/T4.md)
<!-- task:T4:end -->

<!-- task:T5:start -->
### T5: 체형 간 동작 전환과 SOMA 실행 환경
상태: done (c8bcd1d)
- 목표: AC-11의 동명 리그 간 양방향 실동작 전환과 별도의 공식 모델 실행 검증.
- 범위: T4 기준 자세와 FK, 두 승인 클립, 격리한 ONNX Runtime. 전신 생성·게임 적용은 별도다.
- 수락: Blender·왕복 1 mm·0.01° 이내, 입력 보호·실제 GPU 연산 증거. 동작의 자연스러움은 사람이 검수한다.
- plan: [체형 간 동작 전환과 SOMA 실행 환경](tasks/T5.md)
<!-- task:T5:end -->

<!-- task:T6:start -->
### T6: MotionBricks 전신 포즈 연결
상태: done (기능 검수 · c8bcd1d)
- 목표: AC-11 중 승인된 두 키포즈 사이를 실생성하고 원래 리그로 복귀한다.
- 범위: 공식 USD 리그, 고정 이동 루트, 전신 조건·GPU 추론·경계 보정, 원래 스킨에서 검수.
- 수락: 양 끝 자세 오차 최대 1 mm·0.01° 이내, 모델 호출 증거, 미승인·손상 입력 차단. 무게감과 타이밍은 사람이 평가한다.
- plan: [MotionBricks 전신 포즈 연결](tasks/T6.md)
<!-- task:T6:end -->

<!-- task:T7:start -->
### T7: SOMA 교환과 미편집 복원
상태: done (c8bcd1d)
- 목표: AC-11·OQ-06에서 승인된 클립의 변환 품질과 원본 보존을 독립적으로 검증한다.
- 범위: T6의 실제 USD 계층·기준 축을 재사용한 77본 교환, 원래 계층으로의 수치 역변환, 미편집 전용 잔차. 추론하지 않는다.
- 수락: 양방향 공통 체인 오차 및 시간축 대조, 원본 바이트 복원, 편집·변조·계보 불일치 거부. 육안 검수 불필요.
- plan: [SOMA 교환과 미편집 복원](tasks/T7.md)
<!-- task:T7:end -->

<!-- task:T8:start -->
### T8: 스킨 교차·접지와 루프 검증
상태: done (c8bcd1d)
- 목표: AC-11·AC-07의 샘플별 관통·접지와 지정 루프 경계를 독립적으로 확인한다.
- 범위: 승인된 클립과 원본 GLB, Rust FK 및 격리 Blender, 지정한 평지와 발 지지 구간.
- 수락: A와 B의 실물 검출 결과, 부호 동치·시간 간격·이동 중복·승인 및 출력 보호 대조.
- plan: [스킨 교차·접지와 루프 검증](tasks/T8.md)
<!-- task:T8:end -->

<!-- task:T9:start -->
### T9: UE 이벤트 호출과 루트 모션 워핑
상태: done (c8bcd1d)
- 목표: AC-11의 마커 호출과 이동 주체·워프 적용을 UE에서 검증한다.
- 범위: 실제 리그의 연속 보행, 두 발의 고정 이벤트, 루트 모션 대조군과 단일 워프 구간.
- 수락: 실제 콜백의 시각·횟수·순서, 워프 전후 엔진 이동 거리 대조.
- plan: [UE 이벤트 호출과 루트 모션 워핑](tasks/T9.md)
<!-- task:T9:end -->

<!-- task:T10:start -->
### T10: UE 54본과 SOMA 77본 양방향 리타겟
상태: done (c8bcd1d)
- 목표: AC-11의 UE 양방향 IKRig 및 IKRetargeter 실증.
- 범위: 공식 77본 USD, CC0 54본과 자체 키포즈 기반 보행, 기존 매핑.
- 수락: 양방향 실제 애니메이션 생성 및 전신 운동, 왕복 정확도 대조.
- plan: [UE 양방향 리타겟](tasks/T10.md)
<!-- task:T10:end -->

<!-- task:T11:start -->
### T11: MoCapAnything V2 커스텀 리그 검증
상태: done (검증 종료 · 미채택)
- 목표: AC-07의 커스텀 리그 영상 추출 분기를 2단계 첫 항목으로 검증한다.
- 범위: 기존 외부 스킨, 자체 제작 단일 시점 동작, 위성 노드의 전처리·추론·결과 적용.
- 수락: 출력과 스킨 보존, 실동작 재생, 시간·추출 정확도·접지·충돌 판정과 인간 검수.
- plan: [MoCapAnything V2 검증](tasks/T11.md)
<!-- task:T11:end -->

<!-- task:T12:start -->
### T12: 사족보행 영상 추출 오차 분리
상태: done (c8bcd1d)
- 목표: AC-07에서 영상 추정과 구현 경계별 오차를 구분한다.
- 범위: CC0 사족보행 GLB의 정지 리그와 실제 보행, 독립적인 정답 주입 대조.
- 수락: 단계별 오차, 변환 대조, 영상 비교 및 검증 한계 명시.
- plan: [사족보행 영상 추출 오차 분리](tasks/T12.md)
<!-- task:T12:end -->

<!-- task:T13:start -->
### T13: 크리처 도약·착지
상태: done
- 목표: AC-07에서 영상 추출 없이 특수 동작을 연출한다.
- 범위: 30본 래브라도의 VLM 키잉, Control Rig 발 제어, 꼬리 시뮬레이션.
- 수락: 키만 적용한 경우부터 단계별 실제 스킨을 대조하고 원본 보존, 접지·관통·이벤트와 연출을 검수한다.
- plan: [크리처 도약·착지](tasks/T13.md)
<!-- task:T13:end -->

- **1단계 후속(로드맵 T12)**: 사용권이 확인된 GEM-X 동작 변환.
- **2단계(로드맵 T8)**: VLM 키잉·Control Rig·시뮬레이션, 기계 구속·Kimodo·영상 참고 및 실사 추출 → 복합 클립 제작·보정·검수. 실사 상용 출고는 OQ-02 결정에 따른다.
- **3단계(로드맵 T15)**: UE 선택·혼합·워핑·IK·물리 → 게임 시나리오와 성능 검수.
- 후속 모듈 작업 번호와 상세 계획은 실행 직전에 정한다.

## 결정 사항
### 엔진에서의 이벤트·워프와 양방향 리타겟
- **Status**: accepted
- **Context**: 저장된 마커는 실행 여부를 보장하지 않는다. 골반이 최상위인 리그에 이동 루트를 덮어쓰면 자세가 무너진다.
- **Decision**: Codex의 실제 CharacterMovement·Motion Warping 대조와 Claude의 콜백 관측을 Gemini로 비교했다. 수동으로 위치를 바꾸지 않고 Montage 프록시를 통해 실제 이벤트를 관측한다. 엔진 IKRig와 IKRetargeter에는 제자리 동작 전용 골반 전달과 동수 체인 매핑을 적용한다.
- **Consequences**: 마커 저장과 실행을 나눠 확인하고, 왕복뿐 아니라 정방향의 회전 변화·좌우 손발 상관을 검사한다. 제자리 리타겟 설정으로 루트 이동 전환이나 손발 고정 품질까지 보증하지 않는다.

### 샘플별 전신 검사
- **Status**: accepted
- **Context**: 발목만 고정해도 종아리 웨이트를 받는 발바닥은 움직인다. 메시 사이만 비교하는 기존 충돌 도구로는 단일 스킨의 자기교차를 찾지 못한다.
- **Decision**: Codex의 고정 접점과 Claude의 중복 끝점·실제 시간 간격 비교를 Gemini로 대조했다. 공용 Rust FK와 GLB 로더, 격리 Blender의 스킨 변형·BVH를 재사용한다. [검사기](../../../packages/total-motion/total_motion/audit.py)와 [리플레이](../../../packages/total-motion/total_motion/_audit_skin.py)가 관절과 실제 표면을 따로 판정한다.
- **Consequences**: 클립당 Blender 기동 1회가 필요하다. 단순 본 프록시, 자체 삼각형 교차 엔진과 중복 스키닝을 도입하지 않는다. 경계 각속도만으로는 직선 이동의 불연속을 검출할 수 없어 선속도도 비교한다. 샘플 검사는 연속 충돌 보증을 대신하지 않는다.

### 원본 복원과 편집 동작의 분리
- **Status**: accepted
- **Context**: 23쌍의 역변환이 정밀해도 미대응 채널과 원본 직렬화까지 자동 복구할 수 없다. 편집한 첫·마지막 키를 생성용 보정으로 덮어써서는 안 된다.
- **Decision**: Codex·Claude의 별도 차분과 계보 결합 제안을 Gemini로 비교했다. 복원은 저장한 투영 바이트를 직접 사전으로 사용한다. 수치 역변환을 사전으로 쓰면 두 실물에서 페이로드가 약 40 KB까지 작아지지만 플랫폼별 부동소수점 재계산과 별도 기준 템플릿에 의존한다. 최종적으로 원본 해시와 재투영 결과를 모두 검증한다.
- **Consequences**: [Zstandard](https://pypi.org/project/zstandard/) 0.26.0과 [bsdiff4](https://pypi.org/project/bsdiff4/) 1.4.4는 BSD 계열이며 Windows Python 3.12 휠로 대조했다. 두 방식 모두 복원 바이트가 일치했다. 처리 시간과 잔차 크기로 Zstandard를 선택했으며 메모리 우위를 주장하지 않는다.

| 방식 (체형 A / B) | 잔차 생성·복원 5회 중앙값 (ms) | 헤더 제외 (바이트) | 최대 작업 집합 (MiB) |
|---|---:|---:|---:|
| Zstandard | 12.40 / 10.01 | 50,682 / 50,927 | 30.57 / 29.50 |
| bsdiff4 | 330.46 / 366.97 | 60,259 / 59,178 | 30.18 / 29.51 |

### SOMA 포즈 조건과 복귀
- **Status**: accepted
- **Context**: 같은 [공식 리비전의 라이선스](https://github.com/NVlabs/motionbricks/blob/54fc563aeaaf819a753d72cc9fdc6713989cdd43/LICENSE)에서 NVIDIA RIG ASSETS의 USD와 변환 자료는 Apache-2.0 조항에, 가중치는 별도 모델 약관에 해당한다. 기준 리그 77본, 추론 특성 30관절, 직접 대응 23쌍은 다른 개념이다.
- **Decision**: 독립 설계 두 건과 Gemini 비교를 바탕으로 공식 USD의 로컬 기준 자세와 월드 바인드 축을 분리해 사용한다. 77본 FK에서 손끝까지 계산하고, 공통 관절 회전·골반을 원래 리그로 복귀한 뒤 끝점을 보정한다. 양발 고정은 명시된 경우에만 기존 해석 IK를 적용한다.
- **Consequences**: 전신 균일 스케일이나 임의의 손끝 오프셋은 필요 없다. 고정 발은 예측 접지와 다르며, 시작과 끝에서 발 위치·회전이 다르면 고정할 수 없다. 이동 루트·별도 이벤트·주석이 있는 클립은 독립된 리타이밍 정책이 필요하다. 골격 목표가 맞아도 실제 스킨 검증이 필요하다.

### 동명 계층의 기준 축과 이동량
- **Status**: accepted
- **Context**: 두 CC0 리그의 팔 길이 차이는 약 22%인 반면 다리는 약 0.24%다. 단일 배율로 원본 좌표를 조정할 수 없다.
- **Decision**: Codex와 Claude의 설계를 Gemini로 대조했다. 월드 기준 축 차이로 회전을 옮기고 두 루트의 변위와 골반의 변위를 구분한다. 원본을 기준 자세로 놓아도 대상 기준 자세를 복원하지 못하는 로컬 회전 복사·단순 공액 변환은 제외한다. 공용 Rust FK와 기존 SciPy 회전 연산을 재사용한다.
- **Consequences**: 원래 시간과 이동 거리는 유지하지만 손발의 월드 위치가 달라질 수 있다. 손잡이 고정·접지는 별도 사지 목표가 필요하다. 임의 비율 조정, 암묵적 IK나 미대응 본 삭제는 하지 않는다. 별도 모델 검사는 골반 입력으로 실행 경로만 확인한다.

### 월드 자세 평가와 방향별 대응표
- **Status**: accepted
- **Context**: [MotionBricks 관절 명세](https://github.com/NVlabs/motionbricks/blob/54fc563aeaaf819a753d72cc9fdc6713989cdd43/motionbricks/assets/onnx/soma/soma_n1.json)는 이름과 순서만 지정한다. 별도 이동 루트와 골반을 한 본에 덮어쓰거나 로컬 회전을 단순 대입할 수 없다.
- **Decision**: 기존 Rust·glam 연산과 단일 대응표의 역방향 생성을 채택했다. 공용 네이티브 코어에서 계층별 FK와 두 분절 해석 IK를 처리하고 Python이 승인·프로파일·파일 전달을 맡는다. 두 기준 자세가 모두 있을 때만 월드 기준 회전 차이를 구한다.
- **Consequences**: [ozz-animation](https://github.com/guillaumeblanc/ozz-animation/blob/master/src/animation/runtime/ik_two_bone_job.cc)의 MIT 두 분절 구현은 별도 C++ 빌드와 SIMD 타입 변환이 필요하고 승인·제어권 검사까지 해결하지 않는다. 기존 glam의 벡터·쿼터니언 연산을 재사용하고 실제 부모 순서·손발 월드 방향·도달 판정만 결합한다. 반복 전신 IK와 추측한 기준 자세는 도입하지 않는다. 이름 대응 성공은 모션 변환이나 엔진 적용 성공이 아니다.

### GLB 모션은 공용 해석기에서 선택적으로 평가
- **Status**: accepted
- **Context**: 표면용 기본 자세만으로는 스킨의 본 순서와 채널별 시각을 알 수 없다. Codex의 Rust 샘플링과 Claude의 원시 채널 제공을 Gemini와 비교했다. 실물은 단위 스케일 채널이 있으며 비관절 부모 아래의 본 축은 Blender에서 루트만 변환된다.
- **Decision**: 기존 gltf-rs·glam을 재사용하고 Rust에서 조상 변환과 샘플을 평가한다. 기하 호출과 분리한 선택 API, 기본 키 합집합과 선택 주파수, 별도 파생 승인을 채택한다. Blender가 GLB·FBX 포맷 변환과 독립 대조를 담당하며 별도 FBX 로더는 만들지 않는다.
- **Consequences**: 모든 본의 로컬 축을 일괄 회전하는 오류와 기존 표면 로딩 비용 증가를 피한다. 원시 편집 곡선 대신 샘플 자세만 반환하며 표현하지 못하는 채널을 조용히 버리지 않는다.

### 승인 클립과 게임 설정 결합
- **Status**: accepted
- **Context**: 클립에 제어 필드를 추가하면 기존 승인 해시가 무효가 된다. Codex의 별도 설정·재검증과 Claude의 접지 재사용·이동 중복 차단을 Gemini와 대조했다.
- **Decision**: 승인된 클립은 유지하고 실행 시 설정을 검증해 원본 경로를 자동 삽입하지 않는 인계본을 만든다. 고정 이벤트는 정확한 샘플, 일반 이벤트는 샘플 사이의 초 단위 시각도 허용한다. [UE Motion Warping](https://dev.epicgames.com/documentation/unreal-engine/motion-warping-in-unreal-engine)과 [Blend Masks](https://dev.epicgames.com/documentation/en-us/unreal-engine/blend-masks-and-blend-profiles-in-unreal-engine)의 제약을 참고하되 엔진 객체를 복제하지 않는다.
- **Consequences**: 원본 재승인 없이 설정을 바꿀 수 있다. 인계 재검증에는 원본과 설정, 해당 승인 목록이 필요하다. 인계 설정 검사는 재생을 대체하지 않는다. 걷기의 실제 이벤트·워핑 실측은 [T9](tasks/T9.md)에서 확인한다.

### Unreal Canvas에서 연출 수정
- **Status**: accepted
- **Context**: 접지나 관통 검사만으로 추진력·리듬·실루엣을 판정할 수 없다.
- **Decision**: 사람이 대상 버전과 시각을 지정하고 가이드 선이나 프롬프트로 변경 의도와 유지할 조건을 전달한다. 지정 구간의 키·제어·시뮬레이션 중 원인이 있는 레이어만 수정한다.
- **Consequences**: 변경 전후를 같은 카메라·속도·원본 시간축으로 대조한다. 연동 구간의 기술 검사를 다시 실행하고, 명시적으로 승인된 버전만 채택한다. 지시가 없으면 불필요한 수정 회차를 만들지 않는다.

### 특수·과격 동작과 크리처 제작
- **Status**: accepted (제작 방침, 실증은 T13)
- **Context**: [인간형](tasks/T11.md)과 [사족보행](tasks/T12.md)에서 공개 MoCapAnything V2의 회전 출력은 동작을 충분히 재현하지 못했다. 전처리를 고치고 참조 회전을 줘도 앞발 전후 움직임은 원본의 15.7%였다.
- **Decision**: 커스텀 리그 영상 추출과 위치 기반 재구성을 채택하지 않는다. VLM이 실루엣·타이밍·궤적을 키잉하고 Control Rig가 접지와 관절 제약을 적용한다. 시뮬레이션은 지연·반동 등 보조 운동만 담당한다.
- **Consequences**: 루트 이동과 접촉 시각을 이중으로 제어하지 않는다. 영상은 목표·참고 자료로 쓸 수 있다. 실사 RGBMoCap의 승인 여부는 별개다.

### 제작 경로와 런타임 조합 분리
- **Status**: accepted (계획)
- **Context**: 한 가지 방법만 고르면 재사용한 하체와 직접 연출한 상체를 함께 다루지 못한다. 영상 생성은 관절 추출을 전제하지 않는다.
- **Decision**: 구간·레이어별로 입력과 고정 조건을 정한다. 게임 인계 항목은 1단계에서 정의하되 제작 검수와 실시간 조합 검수는 분리한다.
- **Consequences**: 추출기가 없어도 목표 영상을 보며 직접 제작할 수 있다. 대신 각 구간의 출처, 이동 주체와 이벤트를 보존하고 UE 실제 평가 결과를 따로 대조해야 한다.

### 클립 자체와 출처 승인의 분리
- **Status**: accepted
- **Context**: 실물은 루트가 정지해도 골반이 이동한다. 파일명이나 자체 선언으로는 평가용 파생본을 가릴 수 없다. Codex의 단일 JSON·별도 승인 목록과 Claude의 분리 저장·계보 검사를 Gemini와 비교했다.
- **Decision**: 단일 JSON에 초 단위 시각과 본별 로컬 이동·회전, 접지·추가 채널을 저장한다. 파일 원본과 별도로 자세의 회전 부호 동치를 검사한다. 표준 라이브러리·NumPy와 공용 사용권 검사를 재사용하고 외부 승인 목록에서 원본까지 확인한다. 별도 GLB 파서는 만들지 않는다.
- **Consequences**: 클립의 재인코딩도 재승인이 필요하다. 다중 파일 불일치와 자체 승인 우회는 막지만 JSON 비용과 승인 목록 관리가 남는다. 거짓으로 승인된 출처는 해시만으로 판별하지 못한다. GLB도 같은 승인 경계를 적용한다.

### 생성기와 왕복 보존의 경계
- **Status**: accepted (제품 계약, 구현 검증 전)
- **Context**: 30관절 부분집합에는 표준 54본의 모든 채널이 없다. 영상 추출에는 생성기가 필요 없다.
- **Decision**: 입력 종류와 무관한 공통 클립과 별도 원본 보존 데이터를 사용한다. 첫 생성기는 데모 런타임 대신 공식 FP32 ONNX 경계를 사용하는 안을 검증한다.
- **Consequences**: 생성기 없이 리타겟할 수 있도록 설계한다. 대신 기준 자세·시간축·프로파일을 추적하고 실제 끝점 보정과 UE 재생을 따로 입증해야 한다.

## As-built
[T1 공통 클립·출처 검사](tasks/T1.md)는 실물 54본·65프레임과 미승인 계보 거부를 검증했다. [T2 게임 인계 계약](tasks/T2.md)은 원본을 유지한 채 Override·Additive 두 설정의 인계본을 발행하고 잘못 짝지은 인계본을 거부했다. 영상 계보는 원본·구간 편집본·재인코딩본의 용도별 권한을 대조했다. 모션 93건과 코어 12건이 통과했다.

[T3 GLB 모션 입력](tasks/T3.md)은 실물 캐릭터와 상자의 기준 자세와 전 프레임을 Blender 5.2.1에 대조했다. 캐릭터의 STEP 119개(각 2키)와 LINEAR 43개(각 65키)를 채널별 시각으로 읽고, 스킨에 포함되지 않은 상위 노드도 평가했다. 상자는 1/24초에 시작한다. 두 경우 모두 최대 월드 위치 차이는 0.0023 mm, 회전 차이는 0.00044° 미만이다. 모션·코어·전사·재질 통합 회귀 403건을 통과했다.

[T4 FK·IK와 양방향 본 대응](tasks/T4.md)은 54본 리그 두 종의 기준 축과 손발 목표 520개를 검증했다. 4개 패키지 회귀 439건이 통과했다.

[T5 체형 간 동작 전환과 SOMA 실행 환경](tasks/T5.md)은 두 54본 리그의 전 프레임을 양방향으로 옮겼다. 공식 FP32 모델로 골반 위치·방향 입력에 대한 GPU 실행을 확인했다. 사용자는 동작을 자연스럽다고 평가했지만 원본의 가슴·광배 변형은 [로드맵 T17](../total-series-roadmap/implementation-spec.md#t17-totalrig-리깅과-변형-품질) 교정 대상이다.

[T6 전신 포즈 연결](tasks/T6.md)은 실제 77본 리그와 전신 8포즈로 생성하고 54본으로 복귀했다. 걷기는 검수 통과, 해머는 키잉과 생성의 결합 기능만 수락했다. 팔 각도·자세·다리 움직임·타이밍은 연출 보정 대상이다. B 원본 스킨은 골반 교차로 인계 보류다.

[T7 SOMA 교환과 미편집 복원](tasks/T7.md)은 두 54본 클립과 공식 77본의 수치 왕복, 미편집 원본 바이트 복원과 편집본의 역변환을 구분해 검증했다. [GEM-X 저장 형식](https://github.com/NVlabs/GEM-X/blob/4aef1452e5df171deff4f293c08e643eb450981e/docs/DEMO.md)의 카메라·전역 파라미터와 원시·후처리 동작은 별도 검증 대상이다. 사용권이 확인된 기존 GEM-X 예측 파일은 아직 확보하지 못했다. 영상 추출과 모델 실행은 포함하지 않는다.

[T8 스킨 교차·접지와 루프 검증](tasks/T8.md)은 A 걷기와 두 체형의 양발 고정 전환에서 통과·실패를 구분했다. UE 5.9 에디터에서 A 걷기의 실제 재생과 곡선·이벤트 저장을 확인했다. [T9 게임 이벤트·워프](tasks/T9.md)와 [T10 양방향 IK](tasks/T10.md)는 후속 UE 5.9 실험에서 보행 1종을 확인했다. 별도 GEM-X 동작은 미검증이다.

[T11 MoCapAnything V2](tasks/T11.md)는 77본 커스텀 리그를 단일 시점 보행 영상으로 검증했다. 기본 BVH 적용은 실패했다. 위치 추정과 명시한 지지 구간으로 만든 별도 후보는 해당 사례의 수치 검사를 통과했지만 제작에는 채택하지 않았다.

[T12 사족보행 진단](tasks/T12.md)은 래브라도에서 영상의 앞발 운동을 관절 위치까지는 추적했으나 회전 예측 시 박자가 어긋남을 확인했다. 같은 위치에서도 리그 기준축과 오프셋에 따라 결과가 바뀌었다. 어댑터의 전신 방향 보정 오차도 별개다. 다른 동작의 참조 포즈와 실제 회전값을 제공해도 앞발 운동 범위가 크게 줄어 커스텀 리그 개념 검증을 실패로 종료했다.

[T13 크리처 도약·착지](tasks/T13.md)는 한 리그에서 직접 키잉·Control Rig 발 제어·꼬리 스프링을 비교했다. UE 5.9 실제 재생과 최종 GLB 265샘플의 기술 검사, 사용자 연출 검수를 통과했다. 승인 영상과 대상 GLB는 Unreal Canvas에서 검수 근거와 함께 보존한다. 다른 동작이나 게임 통합의 승인은 아니다.

- AC-11 (생성·양방향 IK), AC-07 (모션 제작), AC-14 (게임 조합): unverified.
