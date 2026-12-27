# Surfacing, UV & Texture Baking Recipes (`TA-Surfacer`)

AI 이미지/3D 생성기를 활용하거나 Blender Cycles에서 하이폴리→로우폴리 PBR·심화 재질·지오메트리 마스크를 베이크할 때 투영 아티팩트와 색공간 왜곡을 방지하는 핵심 방법론이다.

---

## 1. 다각도 레퍼런스 준비 및 디라이팅(Delighting)

단일 3/4 각도 컨셉 이미지만으로 모델링이나 텍스처 투영을 진행하면 가려진 뒷면이나 관절 소켓이 뭉개진다.
1. **뷰당 유효 해상도 확보**: 한 장의 이미지 시트에 너무 많은 뷰를 구겨 넣어 디테일이 뭉개지지 않도록, 에셋 복잡도에 맞춰 직교 뷰·대각 뷰·기믹 클로즈업 시트를 분할 생성해 각 뷰의 해상도를 보존한다.
2. **Delighting (그림자 및 하이라이트 제거)**:
   - 파츠별 모델링 레퍼런스나 멀티뷰 텍스처 투영 입력 이미지는 캐스트 섀도우와 스페큘러 하이라이트를 제거해 **순수 플랫 디퓨즈(Albedo)** 상태로 만든다.
   - 가려져 있던 뒷면과 결합 소켓 형상을 명확히 복원("Cleaner, Readable, Buildable")한 뒤 투영·모델링에 사용한다.

---

## 2. UV 언래핑 및 트림 시트(Trim Sheet) 매핑

1. **비중첩 `UV0` 및 아일랜드 패딩**:
   - 베이킹 대상 로우폴리 메시는 `[0, 1]` UV 공간 내에 의도치 않은 중첩(Overlap)이 없어야 하며, Mipmap 블리딩이 발생하지 않도록 텍스처 해상도에 비례한 아일랜드 간 여백(Margin)을 확보한다.
   - 내부에 맞닿은 면이 있는 서브파츠들을 그대로 합쳐 자동 언랩하면 텍스처 공간이 낭비되므로, 먼저 매니폴드 솔리드로 정리하거나 서브파츠별로 언랩한 뒤 단일 아틀라스로 패킹한다.
2. **트림 시트 UV 매핑 순서**:
   - `Bevel` 등 생성형 모디파이어를 먼저 Apply한 뒤 트림 시트 UV 밴드를 매핑해야 베벨 면에도 정상적인 UV가 할당된다.
   - 트림을 쓰지 않는 단색 서브파츠라도 UV가 `(0, 0)` 모서리(경계 심 픽셀)에 몰려 있지 않도록 평탄한 기본 영역으로 UV를 펼쳐 둔다.

---

## 3. 헤드리스 PBR 기본 경로, 로컬 원점 베이킹 및 색공간 보호 (필수)

### 0. 헤드리스 하드서피스 PBR 제작 기본 경로 (단색·임시 베이크 금지)
- 넓은 면의 반사는 코너 노멀과 실제 베벨로 먼저 확인한다. 반복되는 얕은 각인은 트림 또는 수식으로 높이를 만들고 실제 폭·깊이와 UV 방향에 맞춰 접선 노멀로 변환할 수 있다. 정면·사선과 게임 크기에서 빛을 움직여 이음새와 깜빡임을 확인한다. 실루엣이나 접촉을 바꾸는 디테일은 메시로 남긴다.
- 하이폴리에서 고유 맵을 베이크하는 경우:
  1. [반실사 표면 레시피](../../../recipes/3d/surface-pbr.md)에 따라 소스 재질을 준비한다. 프로젝트가 허용하는 경우에만 외부 맵을 쓴다.
  2. 디테일 결합 & 베이크: `LP_export` + `HP_bake_only`(리벳·판자 홈·용접 비드·챔퍼)를 `$env:AGENT_SKILLS_DIR/blender-skills/blender-texture-baking/scripts/bake_maps.py`로 베이크한다 (`--maps basecolor normal ao curvature roughness metallic --pack-orm --directx`).
  3. **금지 사항**: `AO=1.0` 상수 채우기, `Roughness`/`Metallic` 단일 상수 고정, `Normal` 맵 생략, `Object Info` 단색 출력으로 때우는 행위를 금지한다.

### A. 로컬 원점 `(0, 0, 0)` 개별 베이킹 & AI 하이폴리 내부 시트 주의
- 여러 파츠가 조립된 상태에서 한꺼번에 노멀·AO·Curvature를 베이크하면 인접 파츠나 관절이 광선(Ray)을 가로막아 케이지 간섭 얼룩이 찍힌다.
- High→Low 베이크를 선택한 파츠는 **자신의 로컬 원점 `(0, 0, 0)`에서 하이폴리와 로우폴리를 1:1 정렬해 개별적으로 지오메트리 맵(`Normal`, `Curvature`, `AO`)을 베이크**한 뒤 조립한다.
- **AI 하이폴리 AO 흑화 방지**: AI 3D 메시 내부에 숨은 시트나 뒤집힌 법선이 남아 있으면 광선이 내부 면에 맞아 AO가 검게 구워진다. 베이크 전 반드시 [retopology.md](retopology.md) §0의 내부 면 정리·법선 일관성 점검과 적정 `ray_distance`(예: `5~10mm`)를 확인한다.
- 파츠 경계를 넘어가는 연속 패턴이나 피부 톤 그라데이션이 필요한 경우에만 조립 후 월드 좌표계 마스크로 보정한다.

### B. 기본·심화 PBR 및 VFX 텍스처 채널 규격과 `Non-Color` 보호
Blender 파이썬 스크립트로 텍스처를 저장할 때 가장 흔한 치명적 버그는 **씬의 View Transform(Filmic / AgX)이 데이터 맵에 적용되어 노멀 방향, 거칠기, 곡률, 버텍스 오프셋 수치가 틀어지는 현상**이다.

| 분류 | 텍스처 채널 | Blender `colorspace` | Unreal 임포트 (`sRGB` / 압축) | 핵심 용도 및 베이킹 방법론 |
| :--- | :--- | :--- | :--- | :--- |
| **기본 PBR & 마스크** | **`BaseColor`** | `'sRGB'` | `sRGB=True`, `TC_Default` | 그림자·웨더링이 배제된 순수 표면 고유색 |
| | **`Normal`** | `'Non-Color'` | `sRGB=False`, `TC_Normalmap` | 탄젠트 공간 법선 (OpenGL→UE 임포트 시 Green 채널 반전 여부 확인) |
| | **`ORM` / `OMR`** | `'Non-Color'` | `sRGB=False`, `TC_Masks` | 채널 패킹 (`R = AO`, `G = Roughness`, `B = Metallic`) |
| | **`Curvature`** | `'Non-Color'` | `sRGB=False`, `TC_Grayscale` | 볼록 모서리(마모) 및 오목 틈새(때) 구동용 지오메트리 마스크 |
| **심화 PBR (재질별)** | **`Emissive`** | `'sRGB'` (또는 HDR) | `sRGB=True`, `TC_Default` | 자체 발광 영역 색상 및 강도 마스크 |
| | **`Opacity / Alpha`** | `'Non-Color'` | `sRGB=False`, `TC_Grayscale` | 반투명/컷아웃(`Masked`) 영역 마스크 |
| | **`SSS / Thickness`** | `'Non-Color'` | `sRGB=False`, `TC_Grayscale` | 피부·밀랍·옥·잎사귀의 빛 투과 두께 맵 (법선 반전 AO 또는 로컬 두께 베이크) |
| | **`Anisotropy / Tangent`** | `'Non-Color'` | `sRGB=False`, `TC_Masks` / `Vector` | 헤어 엔젤링(스트립 진행 방향 UV 정렬) 및 브러시드 메탈 이방성 하이라이트 |
| | **`ClearCoat`** | `'Non-Color'` | `sRGB=False`, `TC_Masks` | 자동차 도장·광택 갑옷·젖은 표면의 2차 코팅층 강도 및 거칠기 마스크 |
| **VFX 연동 (부가 요소)** | **`VAT (Pos / Rot)`** | `'Non-Color'` (`EXR`/`16-bit+`) | `sRGB=False`, `TC_HDR` / `VectorDisplacement` | 정점 위치·회전 애니메이션 베이크 (필터링 `Nearest`, Mipmap 비활성화 필수) |
| | **`FlowMap`** | `'Non-Color'` | `sRGB=False`, `TC_VectorDisplacement` | 용암·에너지 혈관·수면 등의 UV 흐름 방향 벡터(`RG`) 기록 |
| | **`Flipbook`** | 컬러 `'sRGB'` / 마스크 `'Non-Color'` | 용도별 분리 | 홀로그램 UI, 표면 스파크/화염 등의 시퀀스 아틀라스 |

- **저장 코드 안전 수칙**:
  - `Non-Color` 데이터 맵을 저장할 때 **절대 `image.save_render()`를 호출하지 않는다** (`save_render()`는 씬의 컬러 매니지먼트 View Transform과 노출값을 강제 적용함).
  - 이미 View Transform이 먹은 이미지를 다시 불러와 `ORM` 등으로 채널 패킹하지 않는다.
  - 반드시 이미지 데이터블록의 `image.colorspace_settings.name = 'Non-Color'`를 먼저 지정하고 베이크한 뒤, `image.filepath_raw = out_path` 설정 후 **`image.save()`**로 원본 버퍼를 직렬화한다.

### C. 베이킹 vs. 인엔진 셰이더 웨더링의 역할 분리
- 텍스처 베이킹 단계에서는 **깨끗한 기본/심화 재질 맵과 순수 지오메트리 마스크(`Normal`, `Curvature`, `AO`)**만 생성한다.
- 모서리 칠 벗겨짐(Edge Wear), 틈새 때(Cavity Grime), 상단 먼지(Top-down Dust)는 `BaseColor`에 고정 베이크하지 않고, 언리얼 엔진 머티리얼에서 실시간 절차적으로 구동한다 ([unreal-lookdev-and-export.md](unreal-lookdev-and-export.md) 참조).
