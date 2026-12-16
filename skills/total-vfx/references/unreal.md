# Unreal Engine VFX Implementation & Live-Editor Recipes

고정된 수치나 정형화된 연출 규칙을 강제하지 않으며, 언리얼 엔진에서 머티리얼·Niagara·에디터 제어를 구현할 때 참고할 수 있는 기술 패턴과 안전 수칙이다.

---

## 1. VFX 마스터 머티리얼 구현 패턴

- **Uber Unlit (Dual Pan + Remapped Erosion + 1D Ramp)**:
  - **좌표 변환 모드**: 기본 UV / 극좌표 말기(`atan2`로 직선 파동을 원형 고리로 변환) / 극좌표 펴기(방사형 플레어를 수직 커튼으로 변환).
  - **극좌표 `atan2` Mip Seam 방지**: `-π`와 `+π` 경계의 1픽셀 밉맵 불연속 선을 막으려면 텍스처 샘플러의 `MipValueMode`를 `Derivative (ddx(TexCoord0), ddy(TexCoord0))`로 설정하거나, 사전 언랩된 링 메시(`SM_VFX_Disc_Ring`)를 사용한다.
  - **리맵 Erosion 수식**: `cut = erosion * (1.0 + soft); alpha = smoothstep(cut, cut + soft, energy)` (`soft >= 0.001` 유지). 이렇게 리맵하면 `erosion = 0`일 때 마스크 값이 `0`인 배경 픽셀까지 완전히 투명해지고, `erosion = 1`일 때 `cut` 경계의 Edge Glow 밴드까지 남김없이 소멸한다.
  - **1D Ramp & Edge Glow**: `tex2D(RampLUT, float2(1.0 - energy, 0.5))`로 온도에 따른 색상을 매핑하고, `abs(energy - cut)` 부근에만 HDR Edge Glow를 더한다.
- **Mesh Reveal & Inverted-Hull Outline**:
  - 정규화 높이 `h` (`0` 베이스 → `1` 팁; 임포트된 메시의 UV 방향에 따라 `TexCoord.y`인지 `1.0 - TexCoord.y`인지 단일 클립으로 선확인)와 버텍스 컬러 `R`(파편별 시차 Stagger)을 조합해 `clip(reveal - R * stagger - h)`로 바닥부터 솟아오르게 한다.
  - **인버티드 헐 외곽선**: `WorldPositionOffset = VertexNormalWS * OutlineWidth`, `Two Sided = true`, `OpacityMask = TwoSidedSign < 0`(뒷면만 렌더링)을 적용하고 본체와 동일한 `reveal`/침식 `clip` 수식을 공유시킨다.
- **Toon Slash (물감/셀 단면 침식)**:
  - `soft` 폭을 좁게(`≈ 0.025`) 잡아 날카로운 셀 단면으로 깎여 나가게 하고, 필요시 더 느리게 패닝하는 어두운 반투명 디테일 레이어를 겹친다.
- **Two-Sided Orb (단일 드로우콜 양면 구체)**:
  - `TwoSidedSign -> Saturate -> Lerp(InnerDark, OuterRim * Fresnel)`로 뒷면(구체 안쪽 공동)은 어둡게, 앞면 외곽은 밝은 프레넬 림으로 한 번에 렌더링한다.
- **Fake-Lit Droplet / Refraction (가벼운 의사 굴절 액체)**:
  - 내부 음영은 `OneMinus -> Power -> * Color`, 굴절은 `Mask -> OneMinus -> Saturate -> Lerp(1.0, 1.25)`로 처리하고 지면 접촉부에는 `Depth Fade`를 건다.
- **국소 WPO & Dither Volume**:
  - 사인파 × 버텍스 노멀 × 버텍스 컬러 마스크로 외곽 흔들림을 주고, 타격 지점 주변만 출렁이게 할 때는 `SphereMask(WorldPosition, HitPosition)`를 곱한다.
  - 반투명 정렬(Sorting) 꼬임이 심한 부피감 메시는 `Masked` 블렌드 모드 + `DitherTemporalAA`를 사용하고, 바닥 균열 데칼은 채널 패킹(`R`: 균열선, `G`: 베벨, `B`: 글로우)으로 처리한다.
- **Post-Process Impact Frame (타격 순간 화면 연출)**:
  - 타격 임팩트 시 2~3프레임 동안 채도 제거(Desaturate) + Step 이진화, 3-샘플 오프셋 색수차(Chromatic Fringe), 또는 `CustomStencil` 구체 영역 마스킹을 포스트프로세스 머티리얼로 적용한다.

---

## 2. Niagara 및 게임 연동 구현 노트

- **속도 비례 스트레치 (`Velocity Stretch`)**: `Sprite Alignment = Velocity Aligned`와 `Scale Sprite Size by Speed` 모듈을 조합해 이동 속도에 따라 진행 방향으로 자연스럽게 늘어나는 스파크·파편을 만든다.
- **캐릭터 소켓 기반 지면 파동 스폰**: 손이나 무기 소켓 위치에서 바닥을 따라 수평으로 퍼지는 충격파를 스폰할 때는 `AnimNotify`에서 **`Attached = false`**로 설정해 소켓의 월드 위치만 취하고 회전은 월드 수평(World-Up)을 유지하게 한다.
- **투사체 리본 트레일 (`Ribbon Renderer`)**: 투사체 이미터에서 `Generate Location Event`(Persistent ID 활성화)를 발생시키고 리본 이미터가 이를 수신하도록 묶어 궤적이 끊기지 않게 한다.
- **반투명 정렬 및 오버드로우 절감**:
  - 겹치는 반투명 레이어들은 `Translucency Sort Priority`를 명시적으로 분리한다.
  - 여백이 많은 방사형 스프라이트는 8-버텍스 `Sprite Cutout` 바운딩을 적용해 투명 픽셀 오버드로우를 줄이되, 애니메이션 도중 실루엣이 잘리지 않는지 확인한다.
- **배칭 및 풀링 (UE 5.8 → UE6 Ready)**:
  - 탄착·파편 등 다빈도 반복 이펙트는 `Niagara Data Channels (NDC)`와 `Stateless Emitter`를 우선 활용한다.
  - 단발성 시스템 스폰 시에는 `ENCPoolMethod::AutoRelease`를 사용하고 `Effect Type`에 거리/인스턴스 컬링을 지정한다.

---

## 3. 라이브 에디터 (`unreal-mcp`) 안전 수칙

- **사전 확인 및 직렬 검증**: 작업 전 현재 열려 있는 프로젝트와 월드가 대상이 맞는지 확인한다. 익숙하지 않은 그래프 조작은 임시 에셋에서 먼저 시험하고, 의존성이 있는 그래프 수정은 **직렬 실행 → 상태 재조회(Read back) → 컴파일 확인 → 저장** 순서를 지킨다.
- **장애 발생 시 즉시 중단**: 에디터 어설션(Assertion), 크래시, 행(Hang), 타임아웃, 연결 끊김이 발생하면 **저장 호출을 포함한 모든 UE 호출을 즉시 멈추고** 로그를 확인해 유저에게 보고한 뒤 재시작 승인을 받는다.
- **뷰포트 및 재생 검증**: 뷰포트 포커스나 리얼타임 토글을 루프로 반복 호출하지 않고, 기능 검증에는 PIE(Play In Editor)를 사용한다. 테스트용으로 바꾼 환경 설정은 작업 종료 시 원복(`finally`)하며, 난수가 포함된 이펙트는 동일 인스턴스를 3회 이상 반복 재생해 일관성을 확인한다.
