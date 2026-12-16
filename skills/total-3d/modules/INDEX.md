# 3D Pipeline Shared Modules Index

**[SKILL.md](../SKILL.md)**의 Step 0 파츠-트랙 분해 및 **[tracks/](../tracks/)** 로드 이후, 해당 트랙이 참조하는 공용 원자 레시피만 선택적으로 읽는다.

| 모듈 | 주요 참조 트랙 | 핵심 내용 |
| :--- | :--- | :--- |
| **[reference-pack.md](reference-pack.md)** | `character-*`, `mecha-vehicle` | 중립 A/T-포즈 정규화, **Lineless 디라이팅 6뷰**, **꼬리·돌출물 6뷰 제외 규칙**, 기구 클로즈업 한계 가드레일 |
| **[direct-modeling-hygiene.md](direct-modeling-hygiene.md)** | `prop-item`, `environment`, `mecha-vehicle` | 7대 디렉팅 원칙, `Cam_Ref` 비례 잠금, Stage A~E, 거리 비례 `LP_export`/`HP_bake_only`, `Boolean→Bevel` 위생, 헤드리스 3층 스케일 PBR |
| **[kinematic-clearance.md](kinematic-clearance.md)** | `prop-item`(가동), `mecha-vehicle`, `character-*` | `owner`/`mate` 접합 소유권, 유압 피스톤 ROM 불변식, 레스트 차감 전 프레임 `BVHTree` Clash (`scripts/clash_check.py`), Blender 5.x `bpy` 안전 수칙 |
| **[retopology.md](retopology.md)** | `character-*`, AI 파츠 | `SQuadGen`(단일 쉘) / `stroke_retopo` / `AutoRemesher`(선택·닫힌 파츠 초안) 라우팅, **AI 메시 `xatlas` UV 기본화**, **내부 잔여 시트·법선 일관성 사전 정리** |
| **[baking-pbr.md](baking-pbr.md)** | `prop-item`, `environment`, `character-realistic`, `mecha-vehicle` | 헤드리스 PBR 경로, 트림 시트 UV 순서, **로컬 원점 `(0,0,0)` 개별 베이크**, `Non-Color` 보호(`image.save()`), AI 내부 시트 AO 흑화 방지 |
| **[shading-npr-anime.md](shading-npr-anime.md)** | `character-anime` | `blender-stylized-npr` 연계, `Standard` 뷰, **Custom Normal Transfer + Face SDF**, `ILM` + `1D Ramp` + `NPR_OutlineNormal` 부위별 아웃라인 |
| **[rigging-and-uaf.md](rigging-and-uaf.md)** | `prop-item`(가동), `mecha-vehicle`, `character-*` | 단일 `root` 본·`SOCKET_*`·`PHYS_` 계약, 원본 `.blend` 인씬 ROM, `Modular Control Rig` (`RigVM`), I2V `"Read, not Tracked"`, Sequencer `AnimSequence` 베이크, TODO(`SkinTokens` + I2V + `MoCapAnything V2`) |
| **[unreal-lookdev-and-export.md](unreal-lookdev-and-export.md)** | 전 트랙 | UE `Substrate Slab/Toon` 채널 연결, `Curvature`/`AO`/`World-Up` 절차적 3D 웨더링 HLSL, `VAT`/`MeshDataInterface` |
| **[unreal-canvas-stages.md](unreal-canvas-stages.md)** | 전 트랙 | 독립 실행 **Unreal Canvas (MCP)** 기반 무상태 스테이지 노드 시각화, 내장 Script 노드(`stage_marker_node`, `stage_cli_node`, `review_gate_node`) 템플릿 및 `Auto+Human` 동시 ON 검수 게이트 |
| **[verification-gate.md](verification-gate.md)** | 전 트랙 | 도메인 프로파일별 Pre-VLM Sanity(`--profile`), 3D Critique Card(`L1→L4`, Pass 1→2 배치 수정), 이종 파츠 룩뎁 캘리브레이션, 충돌체·LOD/Nanite·2단 라운드트립 |
| **[viewport-timelapse.md](viewport-timelapse.md)** | Optional | 유저가 실시간 블렌더 모델링 타임랩스 녹화를 명시 요청했을 때만 참고 |
