# Track: Environment & Modular Architecture (`environment`)

배경, 건축 모듈러 키트, 트림 시트·타일링 표면, 식생(Foliage), 지형·PCG 배치 에셋 전용 완결 플레이북이다.
- **자율성 정책**: **2회 HITL 체크포인트 후 자율 양산** — ① 그레이박스·그리드 스냅·플레이어 동선 스케일 승인 → ② 대표 Trim Sheet & Master Material 1종 룩뎁 승인 → 이후 모듈 바리에이션·식생·PCG 배치는 자율 완주. *(유저가 자율 완주를 명시하면 체크포인트 생략 가능.)*
- **Pre-VLM Sanity 프로파일**: `--profile env-trim` (타일링 Normal + Roughness + BaseColor 검증; 고유 AO 미사용 시 오탐 방지).
- **필수 모듈**: [direct-modeling-hygiene.md](../modules/direct-modeling-hygiene.md), [baking-pbr.md](../modules/baking-pbr.md), [verification-gate.md](../modules/verification-gate.md), [unreal-lookdev-and-export.md](../modules/unreal-lookdev-and-export.md).

---

## 1. 환경 에셋 핵심 원칙 (단품 소품과 다른 점)
1. **그리드 스냅 & 피벗 규약 우선**: 모든 건축 모듈(벽·기둥·바닥·창틀·계단)은 통일된 미터 그리드(예: `1m / 2m / 4m` 단위, 벽 두께 `0.2~0.4m`)에 맞추고, **피벗을 항상 모듈의 바닥 코너(또는 중심 하단) 그리드 교차점**에 고정해 UE 조립 시 틈새·빛 샘(Light Leak)을 원천 차단한다.
2. **Trim Sheet + Tileable 우선 (고유 베이크 최소화)**:
   - 모든 벽/기둥마다 고유 `0-1` 4K 맵을 굽지 않는다. 공용 **Trim Sheet**(몰딩·코니스·금속 프레임·석재 단차)와 **Tileable PBR**(벽돌·석재·목재·콘크리트, Poly Haven CC0 + Macro/Medium/Micro 변주)로 텍셀 밀도(`5.12~10.24 px/cm`)를 월드 전체에서 균일하게 유지한다.
   - 반복감 제거는 UE 마스터 머티리얼의 **World-Aligned 텍스처, Vertex Paint 3채널 블렌딩, Mesh Decal, Runtime Virtual Texture(RVT)**에 위임한다.
3. **리깅 금지 · 셰이더 모션 전용**: 환경·식생에 스켈레탈 리그를 달지 않는다. 바람·물결·흔들림은 전부 **WPO(Pivot Painter / Vertex Color 바람 가중치)** 또는 **VAT**로 구동한다.
4. **식생(Foliage)**: 나뭇잎·풀은 Geometry Nodes 또는 카드 클러스터(`Two-Sided Foliage` + `SSS/Thickness` + 알파 컷아웃)로 제작하되, **과도한 투명 여백으로 인한 Overdraw**를 막기 위해 카드 실루엣에 맞춰 폴리곤을 타이트하게 자른다.

---

## 2. Phase 1 → 4 선형 체크리스트

### Phase 1. 그리드 스펙 & 그레이박스 블록아웃 (**HITL Checkpoint 1**)
1. 플레이어 캡슐 스케일(기본 높이 `1.8m`, 반경 `0.35m`, 문폭 `≥ 1.2m`, 천장고 `≥ 3.0m`)과 그리드 단위를 확정한다.
2. 단순 매스로 모듈 키트 목록(`Wall_4m`, `Corner_Out`, `Arch_4m`, `Floor_4x4`, `Pillar` 등)을 `assembly/greybox.blend`에 조립해 **조립 정합·실루엣·플레이어 통과 유격**을 렌더한다.
3. *(HITL 1)* 그리드·비례·모듈 구성을 확인받는다.

### Phase 2. 대표 Trim Sheet / Tileable 룩뎁 (**HITL Checkpoint 2**)
1. **Trim Sheet 제작**: `Bevel`·`Solidify` Apply 후 트림 UV 밴드 매핑([baking-pbr.md](../modules/baking-pbr.md) §2).
2. **Pre-VLM Sanity**:
   ```powershell
   uv run --no-project --with pillow --with numpy python "skills/shared/review_sheet.py" `
     --check-pbr-maps --profile env-trim --normal textures/T_Trim_N.png --roughness textures/T_Trim_R.png --basecolor textures/T_Trim_BC.png
   ```
3. 대표 모듈 1~2종에 Trim + Tileable을 입혀 중립 라이트 + Grayscale 명도 시트(`compare_pass1.png`)를 뽑고 *(HITL 2)* 톤·텍셀 밀도를 확인받는다.

### Phase 3. 모듈 키트 양산 & Pass 2 보강 (자율)
1. 확정된 Trim/Tileable 규약으로 나머지 모듈·파손 바리에이션·식생·PCG 프록시를 일괄 제작한다(통제된 비정형성: 폭·단차·기울기 미세 변주, 균일 격자 금지).
2. 조립 테스트 씬에서 **모듈 이음새(빛 샘/Z-fighting), 심리스 타일링 반복감, 텍셀 일관성**을 Pass 2로 일괄 보정한다.
3. `qa_check.py --profile game` + `mesh_stats.py`로 `L4` 위생 검증.

### Phase 4. 충돌체, Nanite/LOD & UE 익스포트
1. **충돌체**: 걸어 다닐 계단·아치·문틀은 `UCX_` 볼록 복합 충돌체로 통로를 정확히 비워 두고, 단순 벽/기둥은 `UBX_` 사용.
2. **Nanite vs LOD**: 불투명 건축/석재 모듈(`SM_`) → Nanite 권장 / 알파 컷아웃 식생·WPO 과다 메시 → LOD 체인(`LOD0~LOD3`) + Impostor.
3. `export_asset.py --preset unreal` → Blender 빈 씬 재임포트(피벗·그리드 치수·스케일 1.0) → UE 임포트 시 `PCG_` / `DA_PCG_` 배치 및 `Player Collision` 뷰모드 검증.

---

## DO / DO NOT 불변식
- **DO**: 모든 건축 모듈은 그리드 배수 치수와 코너/하단 피벗을 엄수하고, 조립 테스트 씬에서 빛 샘이 없음을 확인한다.
- **DO**: 단품 히어로 장식물(동상·보물상자·가로등)이 배경에 포함되면 `prop-item.md` 트랙으로 위임해 제작 후 합류한다.
- **DO NOT**: 모든 벽/바닥 모듈에 고유 4K UV 베이크를 남발하지 않는다(VRAM 폭증 및 텍셀 불일치 원인).
- **DO NOT**: 두께 없는 단면 벽(Zero-thickness plane) 금지(양면 빛 샘·라이트맵/Lumen 오류 원인).
