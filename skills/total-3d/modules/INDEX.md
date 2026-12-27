# 3D Pipeline Shared Modules Index

[단계별 모듈](../README.md) 중 현재 공정에 필요한 것만 읽습니다. 재료·부위별 판단은 [요소별 레시피](../SKILL.md#요소별-레시피)에서 찾습니다.

| 모듈 | 대응 단계 ID | 주요 참고 트랙 | 핵심 내용 |
| :--- | :--- | :--- | :--- |
| **[reference-pack.md](reference-pack.md)** | `Concept`, `Split` | `character-*`, `mecha-vehicle` | 중립 A/T-포즈 정규화, **Lineless 디라이팅 6뷰**, **꼬리·돌출물 6뷰 제외 규칙**, 기구 클로즈업 한계 가드레일 |
| **[direct-modeling-hygiene.md](direct-modeling-hygiene.md)** | `S1` | `prop-item`, `environment`, `mecha-vehicle` | 7대 디렉팅 원칙, `Cam_Ref` 비례 잠금, Stage A~E, 거리 비례 `LP_export`/`HP_bake_only`, `Boolean→Bevel` 위생, 표면 레시피 연결 |
| **[kinematic-clearance.md](kinematic-clearance.md)** | `Split`, `Assemble`, `Rig` | `prop-item`(가동), `mecha-vehicle`, `character-*` | `owner`/`mate` 접합 소유권, 유압 피스톤 ROM 불변식, 레스트 차감 전 프레임 `BVHTree` Clash (`scripts/clash_check.py`), Blender 5.x `bpy` 안전 수칙 |
| **[retopology.md](retopology.md)** | `S2` | `character-*`, AI 파츠 | **`total-retopo`(OpenClare 프로세스 격리 + Blender)** 5개 기하 프로파일 라우팅, VLM 가이드 정제, `socket_collar`, 선택 `stroke_retopo` 수동 후보정, AI 메시 `xatlas` UV, [정적 메시 진단](../../../packages/total-retopo/README.md#static-mesh-audit) |
| **[baking-pbr.md](baking-pbr.md)** | `S3` | `prop-item`, `environment`, `character-realistic`, `mecha-vehicle` | 헤드리스 PBR 경로, 트림 시트 UV 순서, **로컬 원점 `(0,0,0)` 개별 베이크**, `Non-Color` 보호(`image.save()`), AI 내부 시트 AO 흑화 방지 |
| **[shading-npr-anime.md](shading-npr-anime.md)** | `S3`, `S4` | `character-anime` | `blender-stylized-npr` 연계, `Standard` 뷰, **Custom Normal Transfer + Face SDF**, `ILM` + `1D Ramp` + `NPR_OutlineNormal` 부위별 아웃라인 |
| **[rigging-and-uaf.md](rigging-and-uaf.md)** | `Rig`, `Motion` | `prop-item`(가동), `mecha-vehicle`, `character-*` | 단일 `root` 본·`SOCKET_*`·`PHYS_` 계약, 원본 `.blend` 인씬 ROM, `Modular Control Rig` (`RigVM`), VideoGen 목표·참고 기반 직접 키잉, 게임 내 클립·절차 조합, Sequencer `AnimSequence` 베이크, 특수 동작·크리처의 VLM 키잉과 보조 시뮬레이션 |
| **[unreal-lookdev-and-export.md](unreal-lookdev-and-export.md)** | `S4`, `Engine` | 전 트랙 | UE `Substrate Slab/Toon` 채널 연결, `Curvature`/`AO`/`World-Up` 절차적 3D 웨더링 HLSL, `VAT`/`MeshDataInterface` |
| **[unreal-canvas-stages.md](unreal-canvas-stages.md)** | 선택 보조 | 전 트랙 | 다중 후보·파츠별 버전 보드가 필요할 때 쓰는 **Unreal Canvas (MCP)** 배치 참고 ([total-board/canvas/](../../total-board/canvas/) 공용 템플릿 연동) |
| **[verification-gate.md](verification-gate.md)** | `Assemble`, `Engine`, 선택 보조 | 전 트랙 | 시각 점검 권장 흐름(`L1→L4`), 선택 Pre-VLM Sanity(`--profile`), 이종 파츠 룩뎁 캘리브레이션, 충돌체·LOD/Nanite·2단 라운드트립 |
| **[viewport-timelapse.md](viewport-timelapse.md)** | 선택 보조 | Optional | 유저가 실시간 블렌더 모델링 타임랩스 녹화를 명시 요청했을 때만 참고 |
