# TotalMaterial — 구현 보고서

> 상태: done | 최종 갱신: 2026-12-18 | [기획](functional-spec.md) · [로드맵 T11](../total-series-roadmap/implementation-spec.md)

## 접근
Stage 4에서 재사용할 파츠 재질을 만들고, 조립·PCG는 고정된 정의와 배치 정보를 제공한다. 동일한 유효 재질로 자동 시트와 UEImport 레시피를 생성한다. 검수 1은 파츠, 검수 2는 조립본, 검수 3은 게임 엔진 결과에만 유효하다.

## 기준 코드 지도
[장면](../../../packages/total-material/total_material/scene.py)은 [공용 GLB 로더](../../../packages/total-core/total_core/glb_io.py)의 표면을 읽는다. [재질](../../../packages/total-material/total_material/materials.py)은 내장 맵이 없는 경우에도 상수로 시작할 수 있다. 정의를 다시 열 때 원본 메시와 유효 재질을 대조한다.

## 변경 대상
| 모듈 | 소유 범위 |
|---|---|
| [재질 API](../../../packages/total-material/total_material/materials.py) · [장면](../../../packages/total-material/total_material/scene.py) | GLB 표면 정규화, 기본 자세, 파츠·슬롯·UV 검증 |
| [재질 라이브러리와 보정](../../../packages/total-material/total_material/look.py) | PBR·얼굴 NPR·신체 NPR·Unlit 구조별 마스터, 인스턴스별 설정 |
| [파츠 발행](../../../packages/total-material/total_material/definition.py) · [조립](../../../packages/total-material/total_material/assembly.py) | 검수본·GLB 참조·중복 제거한 맵, 배치별 변환과 유효 설정, UE 인계 |
| [자동 시트](../../../packages/total-material/total_preview/render.py) · [셰이더](../../../packages/total-material/total_preview/shaders.py) | GGX·환경광·ACES 또는 Standard NPR, FaceSDF·ILM·아웃라인, 조명 스윕 |
| [CLI](../../../packages/total-material/total_material/cli.py) · [테스트](../../../packages/total-material/tests/) | 독립 실행, 실물·회귀 검증 |

### 범용 실행 계약
- Python 3.12 이상과 공용 코어를 사용한다. `total-material define`과 `total-preview render`는 GLB 단독 또는 Stage 3 폴더·목록·개별 맵을 받는다. 직접 플래그와 `--request`는 같은 경로를 쓰며 입력 해시를 자동 계산한다.
- 기본 및 슬롯별 `workflow`: pbr, npr_unlit, npr_face, npr_body, trim. `base_color`, `normal`, `orm`, `face_sdf`, `ilm`, `emissive`, `alpha_mask`와 `two_sided`, `alpha_cutoff`, `uv_set`을 명시할 수 있다. 표면 ID·UV·색공간·해시 불일치를 거부한다.
- `material.json`과 시트로 검수 1을 진행한다. `total-material calibrate`는 배치별 변환·보정만 적용한다. 보정된 시트와 `recipe.json`은 동일한 마스터·인스턴스 설정에서 나온다. 검수 2 이후 UEImport가 실제 재질을 적용한다. 별도 구형 명령 분기나 원본 전체 복제를 요구하지 않는다.

## 건드리지 않을 곳 (경계)
원본 에셋과 엔진 소스를 바꾸지 않는다. 별도 뷰어를 만들지 않는다. 외부 전문 모듈을 import하지 않는다. 원본의 엔진 승인 상태를 계승하지 않는다.

## 리스크 / 롤백
동일 경로 덮어쓰기, 누락·중복·해시 불일치가 있으면 새 버전을 연결하지 않는다. 원래 파츠 재질과 마지막 정상 조립본을 유지한다. Canvas 네이티브 GLB에는 커스텀 NPR과 배치용 보정이 자동 적용되지 않는다.

## 검증 계획
- `python -B -m pytest -q packages/total-material/tests`와 설치된 두 명령을 확인한다. 파츠 설정·다중 배치·교체 맵·컬러·노멀·실패 전파를 대조한다.
- 권리 확인된 Prop 2종, Head, Body 양 트랙에서 `define`으로 1024px 시트와 레시피를 새 프로세스에서 6회씩 저장한다. 2초 미만 필수·1초 미만 목표를 구분한다. [UE 비교 기준](../../../research/legacy-models/total-head/total_head/ue59_verify.py)의 ±90° 볼 휘도차 변화 방향 및 0.008 하한을 확인한다.
- 동일한 파츠를 두 배치로 재사용하고 세 가지 스케일에서 한 슬롯만 수정한다. 원본과 시트·맵·레시피 해시, Canvas 표시와 UE 실검증을 별도로 판정한다.

## 작업 분할
<!-- task:T1:start -->
### T1: 재질 입력과 UE 레시피
상태: done
- 목표: AC-10 (Stage 4 프리뷰) 중 렌더와 UE의 재질 데이터 일치.
- 범위: 호출자가 제공한 슬롯·UV와 기존 번들, 선택적 전사 결과를 검증하고 메모리에서 레시피를 만든다.
- acceptance: 패키지에서 `python -m pytest tests` 통과, 잘못된 입력 거부, 같은 입력에서 같은 레시피, 독립 리뷰 통과.
- 선행: 로드맵 T10 허브 통합. 사람 확인 필요: 없음.
- plan: [T1 재질 입력과 UE 레시피](tasks/T1.md)
<!-- task:T1:end -->

<!-- task:T2:start -->
### T2: GLB 기본 장면과 실제 재질 연결
상태: done
- 목표: AC-10 (Stage 4 프리뷰) 중 실물 GLB 입력과 재질 일치.
- 범위: 기본 자세의 월드 변환, 정준 축, UV와 재질 슬롯. 애니메이션 제외.
- acceptance: 실물 GLB의 AABB·파츠·재질·UV 및 손상 입력 거부 테스트 통과.
- 선행: T1 재질 API. 사람 확인 필요: 없음.
- plan: [T2 GLB 장면](tasks/T2.md)
<!-- task:T2:end -->

<!-- task:T3:start -->
### T3: 실물 재질 렌더와 Stage 4 시트 발행
상태: done
- 목표: AC-10 (Stage 4 프리뷰) 중 조명 비교와 발행.
- 범위: 오프스크린 렌더, 시트와 보고서, CLI.
- acceptance: 실물로 CLI 실행, 1024px 시트와 해시 일치, 조명 반응 확인, 실패 시 바인딩 미발행.
- 선행: T1 재질과 T2 장면의 검증·리뷰 통과본. 사람 확인 필요: 없음.
- plan: [T3 렌더와 시트 발행](tasks/T3.md)
<!-- task:T3:end -->

<!-- task:T4:start -->
### T4: 파츠 재질 정의와 조립별 룩 보정
상태: done
- 목표: AC-10 파츠 재사용과 배치별 조립 보정, UEImport 인계.
- 범위: 파츠 정의·공유 마스터·배치별 인스턴스·렌더 백엔드와 호환 진입점.
- acceptance: 원본 불변, 반복 배치 분리, 시트와 인계 일치, 변경된 원본·중복·미해결 타깃 거부.
- 선행: T1~T3. 검증한 Canvas Script의 실행 승인 완료.
- plan: [T4 파츠 정의와 룩 보정](tasks/T4.md)
<!-- task:T4:end -->

<!-- task:T5:start -->
### T5: Canvas 실패 전파와 정상본 보존
상태: done
- 목표·범위: AC-10의 실앱 부정 대조.
- acceptance: 잘못된 요청과 주 산출물 누락 모두 성공 버전 미발행, 기존 정상 카드와 파일 불변.
- 선행: T4. 별도 권한 완화 없음.
- plan: [T5 실앱 실패 전파](tasks/T5.md)
<!-- task:T5:end -->

<!-- task:T6:start -->
### T6: 선언형 슬롯 재질·외부 맵
상태: done (범용화 90ba351)
- 목표: AC-13 (범용 GLB 인계) · AC-10 (재질·조립 룩)
- 범위·수락: scene·materials·definition에서 공용 표면을 읽고 기본값과 슬롯별 선언을 합친다. 내장값·전사 목록·개별 맵을 검증하고 임의 이름과 같은 이름 충돌, 다중 UV를 대조한다.
- 선행: [TotalTexture T10 공용 GLB 로더](../total-texture/tasks/T10.md) · 사람 확인 필요: 아니오 · [실행 계약](tasks/T6.md)
<!-- task:T6:end -->

<!-- task:T7:start -->
### T7: 프리뷰·조립 보정·레시피
상태: done (범용화 90ba351)
- 목표: AC-13 (범용 GLB 인계) · AC-10 (재질·조립 룩)
- 범위·수락: look·recipe·assembly·render·shaders와 CLI를 같은 유효 재질로 연결한다. 5개 워크플로, 발광·알파, 단독 렌더, 반복 배치 격리, 레시피 일치와 시간 예산을 측정한다.
- 선행: T6 선언형 슬롯 재질 · 사람 확인 필요: 아니오 · [실행 계약](tasks/T7.md)
<!-- task:T7:end -->

<!-- task:T8:start -->
### T8: 범용 통합 검수·정적 가드
상태: done (범용화 90ba351)
- 목표: AC-13 (범용 GLB 인계) · AC-10 (재질·조립 룩)
- 범위·수락: 세 패키지를 --with-editable로 설치해 전체 회귀와 금지어·개인 경로 감사를 수행한다. 공용 실물에서 가이드부터 배치 보정까지와 전사 생략 경로를 검증한다. Canvas 정상·실패 및 시트 품질은 별도로 대조한다.
- 선행: T7 프리뷰·조립 보정과 [TotalTexture T12 그래디언트·데칼·재질 인계](../total-texture/implementation-spec.md) · 사람 확인 필요: 아니오 · [실행 계약](tasks/T8.md)
<!-- task:T8:end -->

## 결정 사항
### 공통 입력과 재질 우선순위
- **Status**: accepted · T6 선언형 슬롯 재질
- **Context**: 두 단계의 파서와 이름별 자동 추론은 재수출·동명 슬롯에서 다른 표면을 가리킬 수 있다.
- **Decision**: [공용 표면 계약](../total-texture/implementation-spec.md)을 사용한다. GLB 내장 맵·상수, 명시한 기본 설정, 슬롯별 설정, 전사 맵, 명시적 표면별 교체 순으로 적용한다. 최종 배치 보정은 조립본에만 둔다.
- **Consequences**: 기존 번들 호환 분기는 두지 않는다. 명시한 참조가 깨졌을 때 내장 맵으로 조용히 대체하지 않는다. 프리뷰와 레시피는 같은 정의를 사용해야 한다.

### 재질 소유권과 조립 보정
- **Status**: accepted
- **Context**: 프리뷰가 재질 정의를 소유하면 자동 시트와 임포터의 설정이 분기하고, 공유 파츠의 수정이 다른 배치로 유출될 수 있다.
- **Decision**: Codex의 정의 해시·배치별 보정과 Claude의 구조별 마스터 공유를 채택했다. Gemini 대조를 거쳐 한 배포판 안에서 재질과 렌더 백엔드를 분리한다. 검증기 복제, Canvas만의 설정 저장, 원본 덮어쓰기는 배제한다.
- **Consequences**: 소스가 바뀌면 다시 정의해야 한다. 맵은 해시별로 한 번 보관하며 GLB는 기본적으로 상대 경로로 참조한다. Canvas는 감독·비교 공간이고 자동 시트는 검수 증거다. UE 실검증을 대신하지 않는다.

## As-built
[T6 선언형 재질](tasks/T6.md)과 [T7 프리뷰·조립](tasks/T7.md)은 동일한 공용 장면을 사용한다. [T8 범용 통합 검수](tasks/T8.md)에서 AC-13 (범용 GLB 인계)과 AC-10 (재질·조립 룩)을 검증했다. 모듈 CLI 30회 모두 1초 미만이었다. Windows 임시 실행 파일 최초 기동은 2초를 넘길 수 있다. 실제 게임용 검수 3은 별도다.

다음은 초기 기술 실증의 범위다.

[T1](tasks/T1.md)~[T3](tasks/T3.md)는 자동 시트 기준선이다. [T4](tasks/T4.md)는 파츠 재사용·배치별 보정과 Canvas 분할 이미지 카드 대조를 통과했다. Canvas Script에서 직접 실행한 10개 렌더 영역은 CLI 기준본과 일치했다. [T5](tasks/T5.md)에서 두 실패 경로와 정상본 보존을 검증했다. AC-10: met. 실제 UEImport와 검수 3은 별도다.

### 최종 문서 인계
범용 경로는 기준 `1f9e3b6` 이후 T6~T8 변경(`90ba351`)과 공용 코어·전사 변경을 함께 인계한다. 초기 기준 `7178f48`, T1~T4 구현 `fa135c4`, T5 실앱 검증 결과를 함께 반영한다. 별도 뷰어 대신 Canvas와 자동 시트를 결합했고 기존 프리뷰 명령을 유지했다. 초기 T4 배치 보정 실증에서는 30회 중 28회가 1초 미만이었다. 현재 범용 경로의 성능은 [T8 모듈 CLI 실측](tasks/T8.md)을 기준으로 한다.
