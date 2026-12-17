# TotalTexture — 구현 보고서

> 상태: done | 최종 갱신: 2026-12-17 | [기획](functional-spec.md) · [로드맵 T14 Stage 3 멀티뷰 전사·합성](../total-series-roadmap/implementation-spec.md)

## 접근
가이드 생성과 전사를 분리한다. 입력 이미지를 만드는 서비스가 없어도 같은 카메라로 다시 베이크할 수 있게 한다.

## 기준 코드 지도
- [Prop 베이커](../../../research/legacy-models/total-prop/total_prop/baking_pbr.py)는 필요한 기하 맵 전체를 출고하지 않는다.
- [TotalMaterial 입력 검사](../../../packages/total-material/total_material/materials.py)는 파츠·슬롯·용도로 교체할 맵을 찾고 원본과 UV가 일치하는지 검사한다. ORM 채널 충돌 거부는 단위 검사와 독립 리뷰를 통과했다. 슬롯은 GLB 인덱스가 아니라 이름이다.

## 실제로 건드린 곳
| 파일·모듈 | 변경 | 근거 |
|---|---|---|
| [패키지](../../../packages/total-texture/) | 가이드·역투영·합성·격리 베이크 | AC-12 전사·합성 |
| 패키지 테스트 | 가림·심·얼굴 맵·미복원 영역 검사 | AC-04 맵 품질 |

### 입출력 계약
CLI:

1. 구현: `total-texture guides --request guide.json --out guides-v1` → `views.json`, 개별 가이드와 시트.
2. 단일 불투명 슬롯 구현: `total-texture bake --request bake.json --out stage3-v1` → BaseColor·진단 마스크·`sheet.png`·보고서 작성 후 [T11 파츠 재질](../total-material/implementation-spec.md) 입력 `textures.json` 발행.
3. 구현: `total-texture gradient --request gradient.json --out gradient-v1` → [T6](tasks/T6.md)의 단일 슬롯 색상 램프와 기하 신호 진단.
4. 구현: `total-texture decal --request decal.json --out decal-v1` → [T7 색상](tasks/T7.md)·[T8 노멀](tasks/T8.md) 데칼 한 장과 [T9 연속면 검사](tasks/T9.md).

`views.json`은 원본 GLB SHA-256, 정준 좌표와 실척, 뷰별 ID·직교 행렬·해상도·픽셀 원점·깊이 방향과 단위·유효 영역을 고정한다. 베이크 요청은 [T5](tasks/T5.md)의 뷰별 정렬 이미지·마스크와 원위상 파일을 참조한다. 그래디언트는 원본 또는 전사본의 BaseColor 한 장을 교체한다. 색상 데칼은 깊이와 월드 노멀로 대상 면을 고른다. 데칼에는 검증된 `blend`를 전달해 원위상의 심을 추적한다. 재질 노멀은 생산자 `bindings`와 기존 `normal`이 있는 Prop에서만 `decal.detail_normal`으로 합성한다. 순서나 파일명으로 카메라를 추측하지 않는다.

`textures.json` 교환 규약(BaseColor 단독 또는 소품의 BaseColor·Normal 한 쌍): `schema=total.texture.set/1`, `glb_sha256`, `maps[]`. 맵마다 `part, slot, uv_set, semantic, path, sha256, color_space`와 노멀일 때 `normal_space`를 기록한다. 경로는 매니페스트 기준 상대 경로다. 파츠·슬롯·용도가 같은 행은 중복으로 거부한다. UV는 식별 키가 아니라 원본과 일치해야 하는 속성이다. 원본의 미변경 슬롯은 유지한다. ORM의 채널은 R=AO, G=Roughness, B=Metallic으로 고정한다. 선택 필드 `channels`를 선언했다면 이 배치와 일치해야 한다.

### 구현 순서
1. 정준 +Z 상단·−Y 정면·+X 해부학적 좌측에서 정면/후면/좌우/상하와 수평 대각 4방향을 렌더한다. 각 뷰에 Clay·Normal·Depth·Color-ID를 출력한다. 시각화용 깊이 PNG가 아닌 원래 수치로 가시성을 판정한다.
2. 가이드의 삼각형 스냅숏에서 파츠별 코너 UV(Prop UV0, Head 피부 BakeUV)를 래스터화한다. 텍셀 중심을 무게중심 좌표로 표면에 복원하고 각 카메라에 투영한다. 소수점 위치에서 가장 앞선 삼각형을 확인하고 색 샘플도 그 표면의 관측으로 제한한다. 가이드에 보이는 양면 재질의 뒷면도 다른 면을 가리지만 전사 대상은 아니다. 유효 마스크·동일 삼각형 ID·깊이 일치·앞면 조건을 모두 만족할 때만 `max(0, dot(N,V))⁴`로 가중해 선형 RGB를 정규화한다. 깊이 허용차는 실척·픽셀 크기와 함께 기록한다.
3. 가중치 합이 0인 영역과 실제 검정을 구분한다. 대응하는 심 경계와 같은 섬의 유효 텍셀로만 인페인트하고 외곽 2~4px 블리드는 다른 섬을 침범하지 않는다. 복원 근거가 없는 영역은 마스크와 면적으로 남기고 성공 처리하지 않는다.
4. [기존 Prop 베이커](../../../research/legacy-models/total-prop/total_prop/baking_pbr.py)는 AO를 내보내지만 Curvature·Position은 출고하지 않는다. Prop은 제공된 AO를 쓰고, Skin 자체 AO는 별도 Blender/Cycles 프로세스에서 격리해 굽는다. 굴곡은 원위상의 부호 있는 이면각, 높이는 정준 좌표의 Z를 쓴다. High→Low가 필요한데 High가 없으면 중단한다.
5. AO·Curvature·정준 Position.Z로 절차적 색상·마스크를 만들고 Color Ramp에 적용한다. 정렬된 데칼 RGBA를 깊이·방향으로 제한한다. 데칼 노멀은 대상 접선 공간으로 변환·합성·재정규화한다. 색만 sRGB로 내보낸다. 기존 얼굴 SDF·ILM·커스텀 노멀을 보존한다. 얼굴 전용 맵 생성은 TotalHead가 담당하며 누락 시 재생성을 요청한다.

## 건드리지 않을 곳 (경계)
원본 UV·위상·소켓·스킨·얼굴 맵, 기존 베이커와 공용 코어를 수정하지 않는다. 공급자와 사용권 증빙은 커넥터가 제공한다.

## 리스크 / 롤백
시트 크롭·시점 불일치, 미해결 맵이나 사용권 누락 시 해당 입력을 반려한다. FLUX.2 Klein 사용 허가는 이 경로의 선행 조건이 아니다. 실패한 산출물은 연결하지 않고 이전 정상 버전을 유지한다.

## 검증 계획
- 전용 가상 환경에서 `uv pip install -e packages/total-core -e packages/total-texture pytest` 후 `python -B -m pytest -q packages/total-texture/tests`. 수치 배열로 동일 각도 혼합, 가림·뒷면 기여 0, 영가중치, 좌표 반전, ID 경계, 섬 간 전염, 램프 양 끝·데칼 알파 및 노멀 길이를 검사한다.
- 수치 회귀 제안: 동일 카메라·해상도에서 유효 표면점의 왕복 투영 오차 최대 0.5px, 같은 상수색 입력을 적용한 심 쌍의 8비트 채널 차이 최대 1. 유효 UV 안에서 미복원 텍셀이 1개라도 남으면 발행하지 않는다. 실제 재질의 의도된 색 차이에 상수색 기준을 적용하지 않는다.
- 실물: 권리 확인된 TotalHead, CC0 `jrpg_chest`·`barramundi`. 10뷰×4종 가이드, 원본 대비 재투영, 심 확대·가림·전사 전후·데칼 시트를 기록한다. 같은 표면의 경계 양쪽을 대조하고 타 파츠 유입·가려진 픽셀 기여·미복원 구멍·심 결함 각 0건을 확인한다.
- [review_sheet.py](../../../skills/shared/review_sheet.py) `--check-pbr-maps`에 PBR은 `--profile pbr-prop --normal … --orm … --basecolor …`, 얼굴은 `--profile char-anime --basecolor … --sdf … --ilm …`을 지정해 종료 0을 확인한다. 평탄도 검사만으로 단조성을 증명할 수 없다. 별도로 [FaceSDF 기준](../../../research/legacy-models/total-head/total_head/texture/face_sdf.py)에 따라 좌우 0~180° 스윕 역전 0건과 가림 오염 0건을 검사한다.
- 생성 서비스 없이 재현하고 TotalMaterial에서 새 맵을 읽은 결과를 원본과 비교한다. 외부 커넥터 미실행은 커넥터 실증으로 집계하지 않는다.

## 작업 분할
<!-- task:T1:start -->
### T1: 10뷰 직교 카메라와 좌표 왕복
상태: done
- 목표: AC-12 (멀티뷰 전사) 중 카메라 교환 규약 확립.
- 범위: 정준 미터 좌표와 뷰별 픽셀·깊이 양방향 변환 및 직렬화.
- acceptance: 패키지에서 pytest 통과, 좌우·상하·깊이 유지, 10뷰 왕복 0.5px 이하, 잘못된 입력 거부.
- 선행: 로드맵 T10 허브 통합. 사람 확인 필요: 없음.
- plan: [T1 직교 카메라](tasks/T1.md)
<!-- task:T1:end -->

<!-- task:T2:start -->
### T2: 10뷰 가이드와 가시 표면 기록
상태: done
- 목표: AC-12 (멀티뷰 전사) 중 가이드와 원시 깊이의 일치.
- 범위: 번들 기본 자세·코너 UV, 가이드 렌더·발행, 독립 교차 검사.
- acceptance: 실물 3종 각각 10뷰×4종, 최근접 표면·가림·해시 검사 통과, 오류 시 발행 차단.
- 선행: T1 직교 카메라. 사람 확인 필요: 없음.
- plan: [T2 가이드와 가시 표면](tasks/T2.md)
<!-- task:T2:end -->

<!-- task:T3:start -->
### T3: 보이는 표면의 UV 역투영
상태: done
- 목표: AC-12 중 가림 오염 없는 선형 RGB 관측.
- 범위: 한 슬롯의 텍셀 복원·소수점 교차·동일 삼각형 샘플·누적 가중치.
- acceptance: 실물 3종의 타 파츠 색 유입 0건, 검정과 미관측 구분, 가림 및 UV 겹침 검사.
- 선행: T2 가이드. 사람 확인 필요: 없음.
- plan: [T3 UV 역투영](tasks/T3.md)
<!-- task:T3:end -->

<!-- task:T4:start -->
### T4: 표면 연결 기반 심 복원과 블리드
상태: done
- 목표: AC-12 중 표면 근거가 있는 영역의 누락 복원.
- 범위: 원위상 대조·심 연결·선형 색 복원·패딩·미해결 마스크.
- acceptance: 실물 관측 불변, 상수색 오차 1 LSB 이하, 근거 없는 성분 발행 차단.
- 선행: T3 역투영. 사람 확인 필요: 없음.
- plan: [T4 심 복원](tasks/T4.md)
<!-- task:T4:end -->

<!-- task:T5:start -->
### T5: BaseColor 베이크와 프리뷰 인계
상태: done
- 목표: AC-12 중 생성기 없는 전사 재현과 Stage 4 인계.
- 범위: 입력 계보·정렬·전사·복원·단일 슬롯 발행 및 실패 진단.
- acceptance: 실제 CLI 간 슬롯·UV·해시 일치, 미지정 맵 불변, 미복원 시 발행 차단.
- 선행: T2 가이드·T3 역투영·T4 심 복원. 사람 확인 필요: 없음.
- plan: [T5 BaseColor 인계](tasks/T5.md)
<!-- task:T5:end -->

<!-- task:T6:start -->
### T6: 기하 신호 기반 그래디언트
상태: done
- 목표: AC-12 중 기하 램프와 TotalMaterial 인계.
- 범위: AO·부호 있는 곡률·정준 Z, 선형 RGB 램프와 단일 슬롯 발행.
- acceptance: 강도 0 원본 유지, 신호 정합과 실물 3종 맵·슬롯 대조.
- 선행: T2 가이드·T4 원위상 검증. 사람 확인 필요: 없음.
- plan: [T6 기하 그래디언트](tasks/T6.md)
<!-- task:T6:end -->

<!-- task:T7:start -->
### T7: 한 시점의 색상 데칼 투영
상태: done
- 목표: AC-12의 정렬된 색상·깊이·표면 방향 입력을 원본 UV에 적용한다.
- 범위: 불투명 슬롯 하나, 가이드 한 시점, BaseColor 한 장.
- acceptance: 가려진 영역과 투명 영역 보존, 권리·해시 검증, 실물 3종의 TotalMaterial 대조.
- 선행: T3 가시성·T5 전사본·T6 합성. 사람 확인 필요: 없음.
- plan: [T7 색상 데칼](tasks/T7.md)
<!-- task:T7:end -->

<!-- task:T8:start -->
### T8: 데칼 노멀의 접선 공간 합성
상태: done
- 목표·수락: 기존 노멀 슬롯이 있는 Prop에서만 색상과 노멀을 함께 발행한다. 중립 입력·비대상 영역과 기존 맵을 보존하고 방향을 검증한다.
- 선행: T7. 사람 확인 필요: 없음.
- plan: [T8 데칼 노멀의 접선 공간 합성](tasks/T8.md)
<!-- task:T8:end -->

<!-- task:T9:start -->
### T9: 심·가림·얼굴 맵 통합 검수
상태: done
- 목표·수락: 원위상을 기준으로 삼각형 경계의 데칼 누락을 검사하고 AC-12·AC-04를 독립 판정한다.
- 선행: T8. 사람 확인 필요: 없음.
- plan: [T9 심·가림·얼굴 맵 통합 검수](tasks/T9.md)
<!-- task:T9:end -->

## 결정 사항
### 데칼의 경계 샘플
- **Status**: accepted · T9
- **Context**: 같은 삼각형의 픽셀만 허용하면 연속된 표면에서도 문양 안쪽이 반투명해진다.
- **Decision**: Gemini 대조를 거쳐 Codex의 투영 선분 추적과 Claude의 공유 모서리·법선 제한을 결합한다. 검증된 원위상에서만 앞면 이웃을 따라가고 접힘·가림은 차단한다. 단일 이웃만 허용하면 가는 삼각형을 넘지 못한다. 단순 가중치 재정규화는 알파와 가림 경계를 왜곡한다.
- **Consequences**: 투영 선분을 검사하는 비용이 추가된다. 원위상이 없는 색상 요청은 보수적인 단일 삼각형 검사를 유지하며 연속면 검수 증거에 포함하지 않는다.

### 데칼 디테일의 접선 기저
- **Status**: accepted
- **Context**: 두 Prop GLB에 접선이 없고 [생산자](../../../research/legacy-models/total-prop/total_prop/baking_pbr.py)는 Cycles 접선 노멀을 굽는다.
- **Decision**: Codex·Claude 독립안과 Gemini 대조에서 공통인 화면축 입력과 선택용 월드 노멀 분리를 채택했다. 두 원본에서 삼각화 불일치가 0건이므로 Blender 코너 접선과 [RNM](https://blog.selfshadow.com/publications/blending-in-detail/)을 쓴다. 삼각형마다 다른 UV 미분 기저만으로 굽거나 기울기를 단순 가산하지 않는다.
- **Consequences**: Blender 프로세스가 추가된다. 미러 방향 부호를 보존하되 원본 슬롯·삼각화·노멀 대응이 틀리면 반려한다. 프리뷰와 게임의 실제 렌더 일치는 별도 검증이다.

### 데칼의 표면 선택과 실제 재질 노멀
- **Status**: accepted · T7
- **Context**: 기존 다중 시점 전사는 관측색을 평균하지만 데칼은 반투명 레이어다. 현재 스냅숏에는 코너의 월드 노멀만 있고 접선 부호는 없다.
- **Decision**: Gemini 대조 후 Codex의 단일 뷰·슬롯과 Claude의 전사본 재사용·탈락 사유 기록을 결합한다. [Blender 투영 페인트](https://github.com/blender/blender/blob/main/source/blender/editors/sculpt_paint/mesh/paint_image_proj.cc)의 가림·심 처리 경계를 참고하고 [Porter–Duff](https://cseweb.ucsd.edu/~viscomp/classes/cse163/sp17/readings/p253-porter.pdf)의 알파 합성을 적용한다. 다중 뷰 평균과 가시성 PNG 의존은 배제한다.
- **Consequences**: 가림 경계에서 모양이 가늘어질 수 있다. 월드 노멀로 방향만 검사하고 기존 재질 노멀은 보존한다. 실제 요철은 접선 기저 확인 후 별도로 합성한다.

### 가이드와 전사가 공유하는 가시 표면
- **Status**: accepted · T2 가이드와 T3 전사
- **Context**: 같은 파츠의 두 면이 겹치면 색상 ID만으로 구분할 수 없다. 시각화한 깊이의 보간은 실루엣에서 앞뒤를 섞는다.
- **Decision**: Codex와 Claude의 독립안은 디스크 삼각형 스냅숏과 CPU 최근접 교차에 수렴했다. Gemini 대조를 거쳐 Codex의 슬롯·삼각형·알파 규약에 Claude의 배정밀도 교차와 독립 전수 대조를 적용한다. 파츠와 GLB의 실제 재질명(예: `Skin_NPR.001`)을 보존한다. 자체 스킨 해석기 중복 대신 격리한 Blender에서 기본 자세와 코너 속성을 얻고, 파츠·슬롯·UV·실척은 원본과 대조한다. 카메라를 바꾸지 않고 픽셀 중심마다 전 파츠를 비교한다. 전사는 같은 표면 데이터로 소수점 위치의 가림도 확인해야 한다.
- **Consequences**: Blender 기동과 CPU 계산 비용을 감수한다. Preview를 import하지 않으며 GL 드라이버나 PNG 정밀도에 가시성 판정을 맡기지 않는다. Head의 GLB 미터 단위와 외부 실물 치수 검증은 구분한다.

### 카메라와 이미지 공급자의 분리
- **Status**: accepted · 카메라 고정과 표면 기반 심 복원
- **Context**: 이미지 순서만으로 카메라와 가림을 복원할 수 없다. 특정 생성기를 강제하면 오프라인 재현도 어렵다.
- **Decision**: 카메라·깊이·유효 영역을 버전별로 고정하고 정렬된 이미지와 합친다. 심 복원은 같은 표면의 근거로 제한한다.
- **Consequences**: 공급자를 교체할 수 있다. 크롭이나 원점이 바뀌면 재정렬하고 유효성 검사를 다시 해야 한다.

### UV 섬 사이의 복원 근거
- **Status**: accepted · 불투명 표면
- **Context**: 상자 몸통과 물고기에 통째로 미관측인 섬이 있다. 화면이나 UV상 가장 가까운 색이 같은 표면에 속한다는 보장은 없다.
- **Decision**: Codex·Claude가 공통 제안한 선형 RGB 조화 보간을 사용한다. Gemini 비교와 원본 검사를 거쳐 Codex의 원위상 검증을 채택한다. 분리한 Blender에서 원본 정점·면을 읽고 코너의 위치·UV를 대조한다. 방향이 반대인 두 면이 공유하는 모서리에서만 코너를 연결한다. 텍셀 중심이 없는 가는 삼각형도 연결이 끊어지지 않도록 원위상 그래프에서 보간한다.
- **Consequences**: 좌표 근접 용접과 전역 OpenCV 인페인트를 배제한다. 검증 가능한 원위상이 필요하며, 근거가 없는 성분은 실패한다. 미관측 세부 무늬를 원본처럼 복제할 수 있다는 뜻은 아니다.

### 그래디언트 신호의 출처
- **Status**: accepted · T6의 자체 기하 신호
- **Context**: Prop은 AO를 제공하지만 Curvature·Position을 출고하지 않는다. 실물 Cycles 자체 베이크의 Position EXR은 정준 좌표와 일치하지 않았다.
- **Decision**: Codex와 Claude의 독립안과 Gemini 대조에 따라 별도 단일 슬롯 명령을 쓴다. Claude의 정준 코너 Z·원위상 이면각·명시적 램프를 기준으로 Codex의 Prop 제공 AO와 Skin 격리 자체 AO를 적용한다. 상수 대체, 임의의 EXR 배율 보정, UV 심에 취약한 접선 노멀 미분은 배제한다.
- **Consequences**: BaseColor만 바꾸며 ORM·Normal·얼굴 마스크는 유지한다. AO는 사용자 지정 램프 신호로만 사용한다. 자체 기하는 별도 High 디테일을 재현하지 않는다.

## As-built
[T1 직교 카메라](tasks/T1.md)는 실물 좌표 왕복과 독립 리뷰를 통과했다. [T2 가이드](tasks/T2.md)는 실물 3종과 독립 재리뷰를 통과했다. [T3 역투영](tasks/T3.md)은 가림 대조와 독립 리뷰를 통과했다. [T4 심 복원](tasks/T4.md)은 독립 재리뷰를 통과했다. [T5 BaseColor 인계](tasks/T5.md)는 실제 CLI 대조와 독립 검토를 통과했다. [T6 그래디언트](tasks/T6.md)는 실물 3종에서 슬롯 격리와 재실행 해시 일치를 확인하고 독립 재검토를 통과했다. [T7 색상 데칼](tasks/T7.md)은 실물 3종에서 전사 회귀와 투영·재질 인계를 검증했다. [T8](tasks/T8.md)은 기존 소품의 접선 노멀을 보존하며 요철을 추가한다. [T9 실물 결과](tasks/T9.md)로 AC-12(전사·합성)와 AC-04(맵 품질)를 충족했다. 단일 삼각형 판정으로는 연결된 표면 안에서도 누락이 생겨 원위상 선분 검사를 추가했다.

### 최종 문서 인계
기준 `7178f48`, 전사·복원 `fa135c4`, 그래디언트와 색상 데칼 `4e11ad2`, 후속 T8·T9 노멀·연속면 검수까지 반영한다. 검증 범위는 비반복 UV의 불투명 슬롯 하나와 한 시점의 정렬 데칼이다. 다중 노멀 레이어나 신규 셰이더를 지원한다는 뜻이 아니다. OQ-01은 별도 생성 서비스의 상용 허가 질문으로 남는다.
