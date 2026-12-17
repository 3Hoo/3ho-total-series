# TotalMaterial — 구현 보고서

> 상태: done | 최종 갱신: 2026-12-17 | [기획](functional-spec.md) · [로드맵 T11](../total-series-roadmap/implementation-spec.md)

## 접근
Stage 4에서 재사용할 파츠 재질을 만들고, 조립·PCG는 고정된 정의와 배치 정보를 제공한다. 동일한 유효 재질로 자동 시트와 UEImport 레시피를 생성한다. 검수 1은 파츠, 검수 2는 조립본, 검수 3은 게임 엔진 결과에만 유효하다.

## 기준 코드 지도
- [Prop](../../../research/legacy-models/total-prop/showcase/jrpg_chest/bindings.json): 파츠 6개가 한 슬롯을 공유한다. UV0, OpenGL +Y, ORM(R=AO, G=Roughness, B=Metallic)을 보존한다.
- [Head](../../../research/legacy-models/total-head/showcase/styleb_2eye/bindings.json): 피부 BakeUV와 별도 눈·구강·헤어, FaceSDF와 ILM을 유지한다.
- [Body](../../../research/legacy-models/total-body/total_body/rig_skin.py): PBR과 NPR의 노멀 강도·맵 구성이 다르다.
- [TotalTexture](../total-texture/implementation-spec.md): `total.texture.set/1`은 GLB 해시와 파츠·슬롯·용도를 기준으로 교체한다. UV는 일치 조건이다. 색공간 불일치, 중복, 잘못된 ORM 선언과 맵 해시를 거부한다.

## 실제로 건드린 곳
| 모듈 | 소유 범위 |
|---|---|
| [재질 API](../../../packages/total-material/total_material/materials.py) · [장면](../../../packages/total-material/total_material/scene.py) | 번들 정규화, 기본 자세, 파츠·슬롯·UV 검증 |
| [재질 라이브러리와 보정](../../../packages/total-material/total_material/look.py) | PBR·얼굴 NPR·신체 NPR·Unlit 구조별 마스터, 인스턴스별 설정 |
| [파츠 발행](../../../packages/total-material/total_material/definition.py) · [조립](../../../packages/total-material/total_material/assembly.py) | 검수본과 스냅숏, 배치별 변환과 유효 설정, UE 인계 |
| [자동 시트](../../../packages/total-material/total_preview/render.py) · [셰이더](../../../packages/total-material/total_preview/shaders.py) | GGX·환경광·ACES 또는 Standard NPR, FaceSDF·ILM·아웃라인, 조명 스윕 |
| [CLI](../../../packages/total-material/total_material/cli.py) · [테스트](../../../packages/total-material/tests/) | 독립 실행, 실물·회귀 검증 |

### 실행 계약
전용 가상 환경에 `uv pip install -e packages/total-material pytest`로 설치한다. 요청 경로는 요청 문서 기준 상대 경로이며 출력은 항상 새 버전이다.

1. **검수 1**: `total-material define --request part.json --out part-v1`. 요청은 `glb`, 선택적 `texture_set`·`settings`와 뷰 설정이다. GLB 옆의 생산자 매니페스트를 읽는다. `material.json`은 `total.material.definition/1`로, 같은 버전의 `source/`와 `textures/`, `bindings.json`(재질 레시피), `report.json`, `sheet.png`와 함께 보관한다.
2. **검수 2**: `total-material calibrate --request assembly.json --out look-v1`. 요청은 `assembly_id`, `placements[]`와 뷰 설정이다. 배치마다 `id`, `material: {path, sha256}`(정의 파일), `transform`(정준 미터 좌표의 4×4 행렬, 열벡터에 곱함), 선택적 `overrides`가 필요하다. 양의 행렬식만 허용하고 얼굴은 상단 +Z를 유지해야 한다. 조립본의 `handoff.json`은 `total.material.handoff/1`, `bindings.json`은 `total.material.assembly/1`이다. 원본 기하의 조립·소켓·간섭 판정은 조립자가 맡는다.
3. **검수 3**: UEImport가 인계 파일과 레시피 해시를 확인하고 조립자가 제공한 기하에 적용한다. 동일한 셰이딩·블렌드·컷오프·양면·커스텀 노멀 정책은 마스터를 공유한다. 배치·파츠·슬롯별 인스턴스를 분리한다. BaseColor만 sRGB이며 노멀은 UE에서 필요한 경우에만 녹색을 반전한다. 실제 UE 에셋 생성과 엔진 승인 자동화는 이 패키지에 포함하지 않는다.

`settings`와 `overrides`는 각각 `[{"part":"Lid","slot":"M_TotalProp_PBR","tint":[1.3,0.8,0.5],"roughness_bias":0.1}]` 형태다. `tint`는 선형 RGB 배율(성분별 0~2), `roughness_bias`는 PBR 거칠기 가산값(−1~1)이다. 지정한 필드만 파츠 기본값을 대체한다. 뷰는 선택적 `yaw`, `pitch`, `azimuth`(도)로 지정한다. 전체·회전·확대와 카메라를 고정한 −135°~135°의 7방위 조명 비교를 분리한다.

**호환**: `total-preview render --request preview.json --out stage4-v1`과 `total.preview.bindings/1`은 기존 자동 시트 소비자용이다. 새 정의 입력은 `define`으로 만든다. [Canvas CLI 템플릿](../../../skills/total-board/canvas/stage_cli_node.py)에는 주 산출물과 시트를 런타임 절대 경로로 분리해 전달한다. [검수 규약](../../../skills/total-3d/modules/unreal-canvas-stages.md)에 따라 같은 버전을 묶는다.

## 건드리지 않을 곳 (경계)
원본 번들, 공용 코어, 엔진 소스를 바꾸지 않는다. 별도 뷰어를 만들지 않는다. 외부 전문 모듈을 import하지 않는다. 원본의 엔진 승인 상태를 계승하지 않는다.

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

## 결정 사항
### 재질 소유권과 조립 보정
- **Status**: accepted
- **Context**: 프리뷰가 재질 정의를 소유하면 자동 시트와 임포터의 설정이 분기하고, 공유 파츠의 수정이 다른 배치로 유출될 수 있다.
- **Decision**: Codex의 정의 해시·배치별 보정과 Claude의 구조별 마스터 공유를 채택했다. Gemini 대조를 거쳐 한 배포판 안에서 재질과 렌더 백엔드를 분리한다. 검증기 복제, Canvas만의 설정 저장, 원본 덮어쓰기는 배제한다.
- **Consequences**: 스냅숏 저장 비용이 들지만 생산자 폴더 없이 재검증할 수 있다. Canvas는 감독·비교 공간이고 자동 시트는 검수 증거다. UE 실검증을 대신하지 않는다.

## As-built
[T1](tasks/T1.md)~[T3](tasks/T3.md)는 자동 시트 기준선이다. [T4](tasks/T4.md)는 파츠 재사용·배치별 보정과 Canvas 분할 이미지 카드 대조를 통과했다. Canvas Script에서 직접 실행한 10개 렌더 영역은 CLI 기준본과 일치했다. [T5](tasks/T5.md)에서 두 실패 경로와 정상본 보존을 검증했다. AC-10: met. 실제 UEImport와 검수 3은 별도다.

### 최종 문서 인계
기준 `7178f48`, T1~T4 구현 `fa135c4`, T5 실앱 검증 결과를 함께 반영한다. 별도 뷰어 대신 Canvas와 자동 시트를 결합했고 기존 프리뷰 명령을 유지했다. OQ-04는 해소됐다. 필수 2초 미만은 30회 모두 통과했고 1초 미만 최적화 목표는 28회 통과했다.
