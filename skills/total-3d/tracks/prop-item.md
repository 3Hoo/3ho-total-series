# Track: Prop & Item (`prop-item`)

정적 소품(`static_prop`), 아이템·무기(`item_weapon`), 단순 가동 프롭(`moving_prop`)의 제작 분기와 함정을 다룬다.

수치와 구성은 해당 스타일의 예시다. 프로젝트 원화·예산·작업 범위가 우선이며 가동·엔진 항목은 요청에 따라 적용한다.

## 유형별 피벗 · 소켓 · 스타일 분기

[전체·파츠별 원화](../../../recipes/3d/reference-pack.md)에서 조립·작동 상태와 가려진 뒷면·경첩까지 맞추고 정준 실척(`m`, `+Z` 상단, `-Y` 정면, `Z=0` 접지)과 트라이·슬롯 예산을 잠근다. 정적 소품은 바닥·접촉면 피벗과 `10~20 px/cm` 밀도를, 장착 무기는 파지·발사 기준 `SOCKET_Grip`·`SOCKET_Muzzle`·`SOCKET_VFX_*`, 1인칭 `20~40 px/cm`, 인벤토리 3/4 뷰를 확보한다. 캐릭터 부착 장비는 본체 캐릭터의 룩뎁(PBR·아니메 NPR·손맵)과 톤을 맞추며, 가동 프롭은 회전축별 독립 메시나 단일 `root` 하위 `100% Rigid` 본으로 나눈다.

특정 표면 방식을 전역에 강요하지 않는다. 저폴리 픽셀·그라디언트 의뢰는 PBR 베이크 대신 바로 [저폴리 손맵](../../../recipes/3d/lowpoly-handpainted.md)을 따르고, 천 매듭이나 감긴 그립은 [천](../../../recipes/3d/fabric.md)·[밧줄](../../../recipes/3d/rope.md) 레시피를 조합한다.

## 조형 · 표면 제작과 가동 함정

실루엣과 파지·접촉에 걸리는 돌출은 실제 메시로 남기고([직접 조형 위생](../../../recipes/3d/direct-modeling-hygiene.md)), 불분명한 코등이 깊이나 음각·양각 여부는 양산 전 대표 시안으로 확인한다. 자유곡면에 생성·정제를 써도 소켓·나사산·가동면은 제외해 원본 치수로 조립한다.

실사·반실사 PBR을 택했다면 단색 BSDF·1단계 노이즈를 금하고 [반사·재질·마모](../../../recipes/3d/surface-pbr.md)로 재료 차이를 세운다. 고유 베이크 시 베이크 전용 원본(`HP_bake_only`)과 게임 메시를 분리해 모디파이어 적용 후 비중첩 `[0, 1]` `UV0`를 펴며(`materials.clear()` 금지), 로컬 원점 [개별 베이크](../../../recipes/3d/baking-pbr.md)에서 `Non-Color` 색공간을 지킨다(트림 공유는 의도된 중첩·밉 번짐 별도 확인).

단순 힌지·걸쇠에서 `1~2mm` 미세 스침을 없애려 궤적 탐색 루프에 빠지지 말고 피벗 오프셋과 개방 순서([12원칙](../../animation-12-law/SKILL.md))로 푼 뒤 [간섭 검사](../../../recipes/3d/kinematic-clearance.md)로 전 프레임을 검증한다.

## 자산 무결성과 선택 엔진 적용

`.blend` 원본(`scale == (1,1,1)`)과 [빈 씬 재임포트 GLB](../modules/verification-gate.md#5-2단-익스포트-라운드트립-검증-export-round-trip)에서 피벗·분리·소켓과 손맵 필터([total-lowpoly](../../../packages/total-lowpoly/README.md))를 확인하고 원화 조건으로 재측정한다. UE 요청 시에만 [언리얼 익스포트](../../../recipes/3d/unreal-lookdev-and-export.md)로 충돌체(`UBX_`/`UCP_`/`USP_`/`UCX_`, `SK_`는 `PHYS_`)를 달고, 가동 장비는 **선행 프리뷰**와 [리깅](../../../recipes/3d/rigging-and-uaf.md) 후 **최종 적용**을 구별한다.
