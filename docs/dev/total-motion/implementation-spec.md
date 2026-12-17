# TotalMotion — 구현 계획

> 상태: planned | 최종 갱신: 2026-12-17 | [기획](functional-spec.md) · [로드맵 T12 모션 Phase 1 · T8 모션 Phase 2](../total-series-roadmap/implementation-spec.md)

## 접근
생성·영상 추출과 리타겟 사이에 공통 클립을 둔다. Phase 1은 첫 생성기와 양방향 IK에 한정하며 생성기 없이 기존 클립도 전달할 수 있도록 설계한다.

## 기준 코드 지도
- [Body 본 계약](../../../research/legacy-models/total-body/total_body/contracts.py): 54본 부모 계층을 정의한다. 조립본의 추가 본은 별도 보존한다.
- [모션 선택](../total-series-roadmap/3d-pipeline-flow.md): 카드 7에서 입력 경로를 고른 뒤 공통 보정과 검수로 합류한다.

## 건드릴 곳
| 파일·모듈 | 변경 | 근거 |
|---|---|---|
| `models/total-motion/` (신규 예정) | 클립·사용권·추론·방향별 프로파일 | AC-11 생성·리타겟 |
| 같은 모듈의 테스트·Blender/UE 스크립트 (예정) | 적용·왕복·충돌·재생 검증 | AC-11 및 AC-07 중 Phase 1 |

### 입출력 계약
예정 CLI(미구현):

1. `total-motion inbetween --request keys.json --out generated-v1` → SOMA 모션과 생성 보고서.
2. `total-motion retarget --request transfer.json --out motion-v1` → 방향별 프로파일을 적용한 클립, TotalBody 적용 시 `motion.blend`·`motion.glb`, 검수 스트립 및 `retarget_report.json`.

- 클립은 소스 형식·버전, 본 이름/부모와 기준 포즈 해시, 시간축, 로컬 단위 쿼터니언(xyzw), 루트 이동(m), 접지 정보, 출처·입출력 SHA-256을 담는다. 모델 Y-up, 정준 Z-up/−Y 정면, UE cm·축 변환은 각 경계에서 한 번만 한다.
- [MotionBricks SOMA 모델](https://github.com/NVlabs/motionbricks/blob/main/docs/soma_model.md)은 30 Hz, [관절 목록](https://github.com/NVlabs/motionbricks/blob/main/motionbricks/assets/onnx/soma/soma_n1.json)은 Hips부터 30개다. [GEM-X Motion](https://github.com/NVlabs/GEM-X/blob/main/docs/DEMO.md)은 `gem_motion_predictions_v1`의 전역 SOMA 파라미터를 사용한다. 2D 관측점 수를 출력 본 수로 간주하거나 별도 GEM 스켈레톤을 추측하지 않는다.

### 구현 순서
1. **추론 전 사용권 검사**. [공식 라이선스 구분](https://github.com/NVlabs/motionbricks#license)에 따라 Apache-2.0 코드, NVIDIA Open Model Agreement 대상 SOMA 가중치, 평가용 BONES 샘플을 분리한다. 승인된 모델 버전·해시와 자체 제작 또는 허용된 입력 계보를 대조한다. 출처 불명·해시 불일치·샘플 및 파생 클립은 이름을 바꿔도 거부한다. 자동 다운로드·약관 동의·체크포인트 재배포는 없다.
   - [FP32 후보의 공식 Git LFS 포인터](https://github.com/NVlabs/motionbricks/blob/54fc563aeaaf819a753d72cc9fdc6713989cdd43/motionbricks/assets/onnx/soma/mmm_v6_soma_fp32.onnx)는 757,864,273바이트, SHA-256 `856419dc72aeb14e591eebf4dd0ea05734a2506ddb00bcd39dd6dac2ad60f4fb`다. 이 값은 대조용이며 사용 승인이나 로컬 파일 검증을 뜻하지 않는다.
2. 출처·해시·약관 검증 후 로컬 FP32 ONNX와 ONNX Runtime을 격리해 연결한다. [Runtime API](https://github.com/NVlabs/motionbricks/blob/main/docs/runtime_api.md)의 과거 4포즈와 목표 1~4포즈를 받고, [ONNX 경계 처리](https://github.com/NVlabs/motionbricks/blob/main/docs/onnx_inference.md)에 따라 양 끝 경계 프레임 제거·끝점 보정·월드 배치 복원을 수행한다. 생성 길이를 임의로 고정하지 않는다. 추론 실패 시 보간으로 대체하지 않는다.
3. [TotalBody 기준 계층](../../../research/legacy-models/total-body/total_body/contracts.py)의 `UE5_HUMANOID_PARENTS`와 실제 스킨을 대조한다. 프로파일은 기준 자세 차이, pelvis와 이동 root 분리, 척추·목·좌우 팔다리 체인, 손발 IK 목표, 축·본 길이 보정과 미대응 채널 정책을 가진다. 무웨이트 단일 root, 단위 스케일, 목 심 `neck_01` 고정, 18채널 표정·눈·헤어를 보존한다.
4. SOMA-X↔54본과 GEM-X의 SOMA 표현↔54본을 각각 양방향으로 평가한다. 직접 표현할 수 없는 손가락·턱·눈 등의 원본 채널과 변환 잔차는 별도 데이터로 보존한다. 동일 출처·시간축·프로파일인 왕복에서만 복원하고 편집된 공통 체인을 원본으로 덮지 않는다. 별도 데이터 없이 30관절만으로 54본 무손실 복원을 주장하지 않는다.
5. 같은 프로파일을 읽는 UE 5.9 Python 빌더로 실제 IKRig·방향별 IKRetargeter를 생성하고 UAnimSequence로 재생한다. JSON 생성과 엔진 적용을 구분한다.

보존 파일 제안(OQ-06 왕복 보존): `total.motion.residual/1`에 원본·변환 클립 해시, 양쪽 스켈레톤과 기준 자세 해시, 시간축·프로파일 해시, 본별 미대응 채널과 잔차를 기록한다. 변환 클립이 바뀌면 자동 복원을 중단한다.

## 건드리지 않을 곳 (경계)
TotalBody 출고물과 스켈레톤 계약을 수정하지 않는다. Kimodo, AI 영상→BiRefNet→MoCapAnything V2, RGBMoCap, VLM 12원칙 비평, Foot-lock·스무딩·루프 보정과 UAF는 로드맵 T8 모션 Phase 2에서 다룬다.

## 리스크 / 롤백
[OQ-05 (가중치 예외)·OQ-06 (왕복 보존)](functional-spec.md)에 따라 공식 SOMA 가중치의 로컬 추론만 허용한다. 보존 파일 누락 시 무손실 복원을 선언하지 않는다. 새 에셋은 분리된 검증 경로에만 작성하고 실패 시 기존 UE 참조를 유지한다. 실패한 산출물은 연결하지 않고 이전 정상 버전을 유지한다.

## 검증 계획
- 계획 명령: `uv run --project models/total-motion --with pytest pytest models/total-motion/tests`. 금지 입력의 추론 전 차단, 잘못된 부모·좌우·단위·시간축, 첫/끝 포즈, 쿼터니언 부호 동치, 발 접지와 왕복 오차를 검사한다. 원본 보존분은 해시로, 공통 체인은 본별 각도·손발 위치·루트 궤적 최대 오차로 보고한다.
- 적격 TotalBody 단독 54본과 [전신 조립본](../../../research/legacy-models/total-body/showcase/README.md)의 기본 계층을 구분한다. 조립본은 56/62본이며 추가 본을 지우지 않는다. 새 액션에 대해 Blender에서 [clash_check.py](../../../skills/total-3d/scripts/clash_check.py) `--actions <action> --step 1 --check-same-bone --out clash.json` 실행. 대상·샘플 수와 제외 쌍을 확인하고 새 충돌 0건을 요구한다. 이 도구는 메시 2개 이상을 요구하고 정지 자세의 접촉 쌍을 제외하므로 별도 전 프레임 비인접 삼각형 자기교차·관통 검사도 통과해야 한다.
- 회귀 기준 제안(실측 전): 같은 기준 자세의 왕복에서 공통 본 회전 최대 1°, 손발·루트 위치 최대 1cm, 고정 접지 구간의 첫 접점 대비 수평 변위 최대 1cm. 원본 보존분의 복원은 별도 검사하며 허용 오차로 원본 누락을 면제하지 않는다. 저장소에 `loop_check.py`가 없어 루프 지정 시에는 모션 패키지 안에서 주기당 루트 변위를 제거한 뒤 경계 포즈와 속도 연속성을 검사한다.
- 실생성 클립, 양방향 왕복, 접지 구간 미끄러짐·루프 지정 시 이음새, UE 5.9 라이브 재생의 프레임 수·이동량·회전량·스트립을 대조한다. 에디터가 없으면 미검증이다. 이 결과로 Phase 2까지 수락하지 않는다.

## 작업 분할
- **1단계(로드맵 T12)**: 공통 클립·출처 검사 → 실생성 → 양방향 IK·왕복 → 전신 충돌·접지·UE 재생 검증. 로컬 가중치 확인 전에는 추론과 무관한 작업만 진행한다.
- **2단계(로드맵 T8)**: Kimodo·영상 동작 추출·RGBMoCap 경로 확장 → 공통 보정과 루프·스트립·엔진 검수. 실사 상용 출고는 OQ-02 결정에 따른다.
- 두 단계 모두 착수 전이다. 모듈 작업 번호와 상세 계획은 실행 직전에 정한다.

## 결정 사항
### 생성기와 왕복 보존의 경계
- **Status**: accepted (제품 계약, 구현 검증 전)
- **Context**: 30관절 부분집합에는 표준 54본의 모든 채널이 없다. 영상 추출에는 생성기가 필요 없다.
- **Decision**: 입력 종류와 무관한 공통 클립과 별도 원본 보존 데이터를 사용한다. 첫 생성기는 데모 런타임 대신 공식 FP32 ONNX 경계를 사용하는 안을 검증한다.
- **Consequences**: 생성기 없이 리타겟할 수 있도록 설계한다. 대신 기준 자세·시간축·프로파일을 추적하고 실제 끝점 보정과 UE 재생을 따로 입증해야 한다.

## As-built
구현 전이다. 공식 모델 포인터만 확인했으며 로컬 가중치·사용권 검사, 추론과 UE 검증은 미실행이다. AC-11 (생성·리타겟), AC-07 (모션 통합): unverified.
