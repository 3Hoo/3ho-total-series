# Track: Anime / Stylized NPR Character (`character-anime`)

ZZZ급 스타일라이즈드 아니메·퍼리(수인) NPR 캐릭터의 분리 판단과 기술 함정을 다룬다. 작화 텍스처만으로 입체를 내는 저폴리 의뢰는 NPR을 강요하지 않고 [저폴리 손맵](../../../recipes/3d/lowpoly-handpainted.md)으로 분기한다.

수치와 구성은 해당 스타일의 예시다. 프로젝트 원화·예산·작업 범위가 우선이며 가동·엔진 항목은 요청에 따라 적용한다.

## 파츠 분리와 베이스 판단

[얼굴·헤어와 전신 조립](../../../recipes/3d/anime-character.md)에서 현재 특징을 확인하고 [베이스 적합성](../../../recipes/3d/character-fit.md#구조를-먼저-고른다)을 판단한다.

3/4 각도의 코·볼·턱선과 그림자 흐름을 따로 설계한다. 전신 생성 한 번으로 얼굴 디테일을 확정하지 않는다. [베이스 목록](../samples/INDEX.md)이나 프로젝트에서 구조와 사용권이 맞는 실물이 확인된 경우에만 피팅을 우선하고, 눈·입 동심원 루프, Face SDF UV, 커스텀 노멀 프록시를 보존한다. 없으면 장비를 제외한 몸체를 직접 설계하거나 부위별 초벌로 시작한다.

안쪽 피부가 절대 노출되지 않고 사지 본을 따르는 통바지·스타킹·부츠·밀착 상의는 원본을 보존한 작업 사본에서 가려진 바디 면을 제거해 대체한다. 반면 스커트, 오프숄더 카디건·오픈 재킷 자락, 망토, 큰 리본은 두께를 준 독립 오픈 쉘로 분리한다(통합 시 가동할 때 자락 끌림·찢어짐 발생). 꼬리·포니테일·날개·투명 안경·의수·무기는 정면 BBox를 왜곡해 투영을 깨뜨리므로 바디 시트에서 빼고 독립 제작하거나 [prop-item](prop-item.md)·[mecha-vehicle](mecha-vehicle.md)을 따른다. 헤어는 테이퍼드 리본·튜브 청크(세로 루프, 끝단 외향 노멀, 엔젤링용 직선 UV)로 구성하며, 인간형 초벌에 선택 [HairDeck](../../total-comfy/workflows/3d-hair-hairdeck.md)을 썼다면 피팅·내부 단면만 정리하고 통짜 리메시를 금한다(퍼리·비인간형 제외).

## UV · 작화 · NPR 셰이딩 함정

분리 셰이딩이 필요한 경우 예를 들어 `Face`(고밀도 대칭 UV), `Hair`(직선 스트립), `Body/Cloth`(체크·망사 왜곡 방지 직사각 UV), 유리가 있으면 `Glass` 슬롯으로 나눈다(예산 `35k~50k tris`, 슬롯 `≤ 5`). 눈매·입술·문양은 [작화 전사](../../../recipes/artwork-transfer.md)로 연결하고, 투영 시트([원화 구성](../../../recipes/3d/reference-pack.md))는 검은 만화 선을 뺀 `lineless flat albedo`로 준비해 턱·귀의 잉크선 투영 오염을 막는다. 얼굴에 탄젠트 노멀맵·강한 AO를 씌우지 않고 [NPR 셰이딩](../../../recipes/3d/shading-npr-anime.md)에 따라 타원체 `Custom Normal` 전사와 `Face SDF`(360° 회전광 검증), 의상·헤어 `ILM`+`1D Ramp`, `Standard` 뷰 변환(`AgX`/`Filmic` 회피), 부위별 외곽선(`NPR_OutlineNormal`, 눈·입 안쪽 `0mm`·외곽 `2~5mm`), 앞머리 눈썹 스텐실을 적용한다.

## 가동 무결성과 선택 엔진 적용

단일 `root` 아래 스커트(4~8본 링)·자락·헤어·꼬리 보조 본, 골반·허벅지 충돌 캡슐, 2D 표정 블렌드셰이프를 두고 극단 포즈의 자락 끌림·관통을 [간섭 검사](../../../recipes/3d/kinematic-clearance.md)로 해소한다. `.blend`와 [재임포트 GLB](../modules/verification-gate.md)에서 `Custom Normal`·외곽선 속성·정준 실척(`1.0`, `+Z` 상단/`-Y` 정면)을 확인하고 GLB 대체 표현 차이를 적는다. UE 요청 시에만 [언리얼 익스포트](../../../recipes/3d/unreal-lookdev-and-export.md)를 쓰며 리깅 전 Toon/SDF **선행 프리뷰**와 [리깅](../../../recipes/3d/rigging-and-uaf.md) 후 물리(`KawaiiPhysics`/`AnimDynamics`) **최종 적용**을 구별한다.
