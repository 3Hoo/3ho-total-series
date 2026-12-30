# Track: Mecha & Vehicle (`mecha-vehicle`)

다파츠 메카, 로봇, 차량, 유압·다관절 기계 조립체 및 캐릭터용 기계 의수·외골격의 분리 판단과 기구·표면 함정을 다룬다. 캐릭터 결합 파츠는 접합 커프스를 `owner` 소켓으로 두고 캐릭터 트랙과 스켈레톤·표면 톤을 맞춘다.

수치와 구성은 해당 스타일의 예시다. 프로젝트 원화·예산·작업 범위가 우선이며 가동·엔진 항목은 요청에 따라 적용한다.

## 블록아웃 잠금과 기계적 접합 · 유압 불변식

바이오메카·외골격은 [몸체와 외장 분리](../../../recipes/3d/character-fit.md)를 먼저 확인한다. 계획과 중립 제작용 원화 단계에서 전체 실척(`m`), 하중 전달 경로, 회전 피벗, `owner/mate` 소켓 직경을 먼저 잠그고 [다방향 원화·기구 도해](../../../recipes/3d/reference-pack.md)와 대조한다. 몸통·사지·장갑판·서스펜션을 기계 계층별로 나누고 반복 사지는 마스터 1종만 인스턴싱한다.

가동 시 관절 빈틈이 비치지 않도록 회전축을 내부 스트럿, 원통 허브+엔드캡, 클레비스 요크, 동축 드럼으로 차폐한다. 피스톤·링키지가 가로지르는 관절은 블록아웃 단계에서 극단 가동 범위(ROM) 전 구간의 스트로크 불변식(`min_dist >= barrel_len`, `max_dist <= barrel_len + usable_rod_len`, 특이점 회피 — [간섭 검사](../../../recipes/3d/kinematic-clearance.md))을 코드로 선검증한다.

## 하드서피스 위생과 로컬 원점 베이킹 함정

카메라 거리에 비례해 게임 메시(`LP_export`)와 베이크 전용(`HP_bake_only`)을 나눈다. 대형 메카 기준 `30~50mm` 미만의 볼트·리벳·용접 비드·패널 홈은 `HP_bake_only`로 분리해 예산(`45k~80k tris`)을 실루엣·두께·클레비스에 집중한다. [직접 조형 위생](../../../recipes/3d/direct-modeling-hygiene.md)에 따라 모디파이어 전 스케일 `(1,1,1)`을 맞추고 `Boolean`을 반드시 `Bevel` 앞에 두어 스플릿 노멀 파손을 막고, `Solidify(material_offset=1)`로 외장 도장과 내부 프레임을 분리한다.

조립 상태 일괄 베이크는 인접 장갑 케이지 간섭을 부르므로 파츠별 로컬 원점 `(0,0,0)`에서 개별 [PBR 베이킹](../../../recipes/3d/baking-pbr.md)(`BaseColor`·`Normal`·`AO`·`Curvature`·`ORM`·도장용 `ClearCoat`, `Non-Color` 보존, [반사·마모](../../../recipes/3d/surface-pbr.md))을 실행한다.

## 강체 리깅 · 간섭 검증과 선택 엔진 적용

[리깅](../../../recipes/3d/rigging-and-uaf.md)은 단일 `root` 아래 기계 계층별 `100% Rigid`로 바인딩해 장갑 왜곡을 막고, 유압 피스톤은 양방향 조준(`DAMPED_TRACK`/`_aim` 헬퍼 본), 유연 호스·케이블만 스무스 웨이트로 처리한다. 극단 ROM(쪼그리기·다리 들기·서스펜션)과 전 프레임에서 피스톤 이탈 및 타 본 파츠 신규 교차 `0`건을 [clash_check.py](../scripts/clash_check.py)로 검증한 뒤 `.blend`와 [재임포트 GLB](../modules/verification-gate.md)(단일 `root`·실척 `1.0`·UV0·액션)를 확인한다. UE 요청 시에만 [언리얼 익스포트](../../../recipes/3d/unreal-lookdev-and-export.md)를 쓰며 리깅 전 도장·웨더링 **선행 프리뷰**와 리깅 후 Control Rig Aim 솔버·`PHYS_` **최종 적용**을 구별한다.
