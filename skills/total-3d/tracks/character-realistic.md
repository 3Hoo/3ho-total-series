# Track: Realistic Character & Creature (`character-realistic`)

실사·반실사 PBR 휴머노이드 캐릭터 및 크리처·몬스터 제작 전용 완결 플레이북이다.
- **자율성 정책**: **단계별 HITL 게이트** — ① Step 0 파츠-트랙 분해표 & 중립 A/T-포즈 시트 → ② 실루엣·해부학 하이폴리/리토포 승인 → ③ 중립 HDRI 피부·눈·헤어 룩뎁 승인 → ④ Stress Pose 리깅 검증. *(유저가 명시적으로 완전 자율을 요청하면 게이트를 자체 시각 비평으로 대체해 완주.)*
- **Pre-VLM Sanity 프로파일**: `--profile char-realistic` (Normal + AO + Roughness + BaseColor + 선택 `--thickness` SSS 두께 맵).
- **필수 모듈**: [reference-pack.md](../modules/reference-pack.md), [retopology.md](../modules/retopology.md), [baking-pbr.md](../modules/baking-pbr.md), [kinematic-clearance.md](../modules/kinematic-clearance.md), [rigging-and-uaf.md](../modules/rigging-and-uaf.md), [verification-gate.md](../modules/verification-gate.md), [unreal-lookdev-and-export.md](../modules/unreal-lookdev-and-export.md).

---

## 1. 파츠 분할 & 숨김 면 원칙 (고정 코스튬 vs 모듈러 커스터마이징)
1. **연속 피부 유지**: 노출된 목·몸통·어깨·사지 피부는 단일 연속 메시로 유지해 관절 꺾임 시 틈을 막는다.
2. **의상 통합 vs 분리 기준**:
   - **고정 코스튬 & 바디 밀착/대체 의상** (바지·통바지·부츠·밀착 상의처럼 안쪽 피부가 절대 노출되지 않는 부위): **가려진 바디 면을 삭제(Deleting Hidden Faces)**하고 의상 메시가 바디를 대체한다(트라이 절감 + Z-fighting·관통 방지).
   - **오버행·유동 의상** (스커트·코트 자락·망토·오픈 재킷·스트랩): **두께(`Solidify`)를 가진 별도 오픈 쉘**로 분리하고, 안쪽 노출 가능 피부/속바지는 완전하게 유지한다.
   - **모듈러 탈착 커스터마이징 게임**: 바디를 삭제하지 않고 부위별 존 분할 또는 엔진 알파 마스크로 숨긴다.
   - **강체 갑옷·의수·무기·장신구**: 갑옷 커프스가 `owner`, 유기체 끝단이 `mate`(내부 연장 + 동일 본 웨이트 공유). 기계 의수/무기는 `mecha-vehicle.md` / `prop-item.md` 트랙으로 분기 제작 후 합류.
3. **헤어·눈**: 머리카락은 찰흙 덩어리 금지 → **헤어 카드(UV 스트립 정렬 + Anisotropy) 또는 UE Groom** 사용. 눈은 각막(굴절/투명) + 홍채 오목 쉘 분리.

---

## 2. Phase 1 → 4 선형 체크리스트

### Phase 1. 파츠 분해표 & 중립 A/T-포즈 레퍼런스 (**HITL Checkpoint 1**)
1. 동적 컨셉이면 **중립 A-포즈(팔 30~45° 하향, 손가락 벌림, 대칭 `X=0`)**로 정규화한다.
2. **시트 분리 원칙**: AI 3D(`3d-gen-trellis2-mv` 또는 `3d-gen-pixal3d-mv`) 및 `UltraTex`용 6뷰 시트는 **디라이팅(그림자·하이라이트 제거, lineless flat albedo)**으로 생성하고, **꼬리·망토·날개·긴 무기처럼 정면 BBox를 왜곡하는 돌출 파츠는 6뷰 바디 시트에서 제외**해 독립 파츠로 제작한다.
3. *(HITL 1)* 파츠-트랙 분해표와 중립 시트를 확인받는다.

### Phase 2. 하이폴리, 리토포/UV & 심화 PBR (**HITL Checkpoint 2~3**)
1. **메시 생성 & 리토포**:
   - 유기체/크리처는 검증된 베이스 메시 변형(SMPL-X / `samples/`) 또는 ComfyUI `3d-gen-trellis2-mv` 또는 `3d-gen-pixal3d-mv` → **내부 잔여 시트 제거 + 법선 일관성 정리** 후 리토포([retopology.md](../modules/retopology.md)).
   - 관절(어깨·팔꿈치·무릎·손가락) 3~4루프, 얼굴 눈·입 동심원 루프(FACS 52+ 대응) 확보. `SQuadGen`은 단일 쉘 파츠에만 쓰고, 변형 핵심 부위는 `stroke_retopo` 또는 수동 루프 보정.
   - AI decimated 메시의 UV는 `smart_project` 금지 → **`xatlas` 또는 의상 경계·뒷목·안쪽 사지 심 언랩**을 기본으로 하고, **얼굴·눈에 고밀도 UDIM/전용 슬롯**을 배정한다.
   - *(HITL 2)* 와이어프레임·해부학 실루엣·파츠 분리 경계 확인.
2. **심화 PBR 베이킹 & 룩뎁**:
   - 로컬 원점 개별 베이크: `BaseColor`, `Normal`, `ORM`, `Curvature`, 피부/귀용 **`Thickness`(SSS)**, 헤어용 `Anisotropy/Tangent`.
   - Pre-VLM Sanity: `review_sheet.py --check-pbr-maps --profile char-realistic --normal ... --orm ... --basecolor ... [--thickness ...]`
   - Pass 1→2 시각 비평(`--grayscale --grid`): 중립 HDRI 아래 피부 톤·언캐니 밸리·눈 반사·이종 파츠(AI 텍스처 vs Blender 강체 파츠) 명도/Roughness 캘리브레이션 → *(HITL 3)* 룩뎁 승인.
   - `L4` QA: `qa_check.py --profile game` + `mesh_stats.py` (35k~80k tris 예산).

### Phase 3. 리깅, Stress Pose & 애니메이션 (**HITL Checkpoint 4**)
1. **휴머노이드**: `blender-character-rigging` (`rigify_build.py` → `bind_mesh.py` → 강체 장신구 `100% Rigid` 양자화 → `rig_check.py --profile unreal` 마네킹 본·단일 `root` 확인).
2. **크리처**: 다족/비인간형 전용 본 체인 + 모션은 `video-gen-minimaxh3` `"Read, not Tracked"` 리듬 독해([rigging-and-animation.md](../modules/rigging-and-uaf.md)).
3. **인씬 검증**: `stress_poses.py`(팔 들기, 쪼그리기, 다리 들기, 목 회전) 렌더 스트립으로 겨드랑이·사타구니·의상 관통 확인 *(HITL 4)* → `clash_check.py` 전 프레임 `0` → `bake_action.py` + `loop_check.py`.

### Phase 4. UE 익스포트 & 라운드트립
1. `export_asset.py --preset unreal_skeletal` (+ `gltf`) → **1단 Blender 빈 씬 재임포트**(단일 `root`, 스케일 `1.0`, 액션 프레임·본 수·UV0 일치).
2. **2단 UE 임포트**: `Substrate Slab`(`MFP`/SSS, Dual-Lobe Spec, Eye Refraction), `PHYS_` PhysicsAsset 콜라이더, `Modular Control Rig` / `UAF` 연결.

---

## DO / DO NOT 불변식
- **DO**: AI 하이폴리 베이크 전 내부 잔여 시트와 뒤집힌 법선을 먼저 제거해 AO 흑화·노멀 스페클을 예방한다.
- **DO**: `smart_project` 대신 `xatlas` 또는 의도된 UV 심을 사용해 텍셀 밀도를 보존한다.
- **DO NOT**: 치마·코트·오픈 재킷을 바디와 1샷 융합한 채 리깅하지 않는다(팔·다리 가동 시 의상 찢어짐).
- **DO NOT**: `Non-Color` 맵(Normal, ORM, Thickness, Curvature)에 `save_render()` 금지(`image.save()` 사용).
