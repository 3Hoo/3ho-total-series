# Track: Realistic Character & Creature (`character-realistic`)

실사·반실사 PBR 휴머노이드 캐릭터와 크리처·몬스터의 분리 판단 및 심화 표면·변형 함정을 다룬다.

수치와 구성은 해당 스타일의 예시다. 프로젝트 원화·예산·작업 범위가 우선이며 가동·엔진 항목은 요청에 따라 적용한다.

## 피부 연속성과 의상 · 부속 분리

노출된 목·몸통·어깨·사지 피부는 관절 꺾임 시 틈이 없도록 연속 메시로 유지한다. 고정 코스튬에서 안쪽 피부가 절대 드러나지 않는 통바지·부츠·밀착 상의는 원본을 보존한 작업 사본에서 가려진 바디 면을 제거해 트라이와 관통·Z-fighting을 줄인다. 반면 스커트·코트 자락·망토·오픈 재킷·스트랩은 두께를 준 독립 오픈 쉘로 분리하고 안쪽 피부나 속바지를 온전히 남긴다(통합 시 사지 가동할 때 찢어짐). 탈착 커스터마이징이면 바디 삭제 대신 존 분할이나 알파 마스크로 숨긴다.

강체 갑옷·의수·무기는 갑옷 커프스를 `owner`, 내부로 연장해 동일 본 웨이트를 공유하는 유기체 끝단을 `mate` 소켓으로 맞물리고 기계·무기 파츠는 [mecha-vehicle](mecha-vehicle.md)·[prop-item](prop-item.md)을 따른다. 머리카락은 찰흙 덩어리 대신 스트립 UV와 이방성(`Anisotropy/Tangent`)을 갖춘 헤어 카드(UE 요청 시 Groom 선택)로, 안구는 굴절용 각막과 오목한 홍채 쉘로 분리한다.

## 위상 · UV · 심화 PBR 함정

중립 A/T 포즈 [원화 구성](../../../recipes/3d/reference-pack.md)에서 투영용 멀티뷰는 디라이팅 시트로 준비하고, 정면 BBox를 왜곡하는 꼬리·날개·망토·장병기는 바디 시트에서 빼고 따로 만든다. [검증된 베이스](../samples/INDEX.md) 변형을 우선하며, 생성 하이폴리를 쓸 때는 베이크 전 내부 잔여 시트·뒤집힌 법선을 제거해 AO 흑화·노멀 스페클을 막는다.

[리토폴로지](../../../recipes/3d/retopology.md)는 주요 관절 3~4루프와 눈·입 동심원 루프(FACS 대응)를 확보하며 자동 쿼드화는 비변형 단일 쉘에만 제한한다. UV는 자동 조각 분할(`smart_project`)을 금하고 의상 경계·뒷목·사지 안쪽 심 언랩이나 `xatlas`로 텍셀 밀도를 지키며 얼굴·눈에 고밀도 슬롯/UDIM을 배정한다(예산 `35k~80k tris`). 파츠별 로컬 원점 [PBR 베이킹](../../../recipes/3d/baking-pbr.md)으로 `BaseColor`·`Normal`·`ORM`·`Curvature`와 피부·귀 투과용 `Thickness`(SSS)를 굽되, 데이터 맵은 `Non-Color` 원본 저장(`save_render` 금지)을 지키고 중립광에서 피부·눈 반사·강체 파츠 간 [재질 균형](../../../recipes/3d/surface-pbr.md)을 맞춘다.

## 변형 무결성과 선택 엔진 적용

[리깅](../../../recipes/3d/rigging-and-uaf.md) 시 강체 장신구는 단일 본 `100% Rigid`로 묶고(크리처는 다족 체인·참고 영상 리듬 독해), 극단 스트레스 포즈의 겨드랑이·사타구니 부피와 의상 관통을 [간섭 검사](../../../recipes/3d/kinematic-clearance.md)로 해소한다. `.blend`와 [재임포트 GLB](../modules/verification-gate.md)에서 단일 `root`, 정준 실척(`1.0`, `+Z` 상단/`-Y` 정면), 본·UV0·액션을 검증한다. UE 요청 시에만 [언리얼 익스포트](../../../recipes/3d/unreal-lookdev-and-export.md)를 쓰며 리깅 전 SSS·안구 굴절 **선행 프리뷰**와 리깅 후 `PHYS_`·Control Rig/`UAF` **최종 적용**을 구별한다.
