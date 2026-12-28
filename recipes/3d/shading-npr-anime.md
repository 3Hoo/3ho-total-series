# Anime & Stylized NPR Shading, Normals & Outline Module

젠레스 존 제로(ZZZ)·호요버스급 스타일라이즈드 애니메 캐릭터 및 NPR 에셋을 위한 셰이딩·커스텀 노멀·SDF·아웃라인 기술 레시피다.
평면 색과 셀 음영을 보존하는 아래 방식에 한해 적용한다. 설치되어 있다면 외부 스킬 **`$env:AGENT_SKILLS_DIR/blender-skills/blender-stylized-npr/SKILL.md`** (`scripts/toon_setup.py`)를 선택할 수 있다.

---

## 1. Blender NPR 룩뎁 기본 규약 (`Standard` 뷰 필수)
- **뷰 변환 `Standard` 고정**: `AgX` / `Filmic`은 평탄한 애니메 컬러의 채도를 죽이고 하이라이트를 압축한다. Blender 룩뎁·비교 시트 렌더는 반드시 `Standard` 뷰 변환을 사용한다(`toon_setup.py`가 자동 설정·복원).
- **조명 구성**: Bloom·강한 월드 AO는 셀 셰이딩 가독성을 망가뜨린다. 균일하고 어두운 월드 + 단일 Key Sun(`NPR_Key`) + 선택적 Rim으로 제어한다.
- **그림자 틴트**: 무채색 회색/검정 그림자는 탁해 보인다. 채도가 살아 있는 보색/쿨 톤(`--shadow-tint`, 예: `(0.6, 0.55, 0.75)`)을 BaseColor에 곱한다.

```powershell
# blender-stylized-npr/scripts/toon_setup.py 대표 호출
blender -b char.blend -P "$env:AGENT_SKILLS_DIR/blender-skills/blender-stylized-npr/scripts/toon_setup.py" -- `
  --objects SK_Face SK_Hair SK_Body --bands 2 --rim 0.35 --spec 0.25 --outline 0.003 --smooth-normals
```

---

## 2. 얼굴 Custom Normal Transfer & Face SDF Shadow Map (핵심)
일반 3D 법선과 탄젠트 노멀맵을 아니메 얼굴에 그대로 쓰면 코·볼·입 주변에 삼각형 얼룩 음영이 생긴다.

1. **타원체 프록시 `Custom Normal Transfer`**:
   - 얼굴을 부드럽게 감싸는 단순 타원체(Ellipsoid) 프록시를 배치하고, 얼굴 메시(Face 버텍스 그룹 마스크)에 `Data Transfer` 모디파이어(`use_loop_data=True`, `data_types_loops={'CUSTOM_NORMAL'}`, `loop_mapping='POLYINTERP_NEAREST'`)를 적용한다.
   - FBX / glTF 익스포트 시 Custom Split Normals가 그대로 엔진으로 전달된다.
2. **Face SDF Shadow Map (엔진용 360° 라이트 그림자 전이)**:
   - 얼굴 전용 대칭 UV(`Face`)에 라이트 수평 각도별 그림자 경계 거리를 기록한 그레이스케일 임계값 맵(`T_<Char>_Face_SDF.png`, `Non-Color`, `sRGB=False`, `TC_Grayscale`)을 준비한다.
   - 엔진 셰이더에서 `LightDir`와 캐릭터 Forward/Right 내적 각도를 `SDF` 임계값과 비교해, 라이트가 360° 회전해도 아티스트가 의도한 2D 그림자 곡선으로 스냅되게 한다.
   - **얼굴에는 일반 탄젠트 노멀맵 및 강한 AO 베이크를 금지**한다.

---

## 3. NPR 채널 패킹 (`ILM` + `1D Ramp` + `Vertex Color`)

| 채널 / 데이터 | 색공간 · UE 압축 | 용도 |
| :--- | :--- | :--- |
| **`BaseColor`** (`T_*_BC`) | `sRGB=True`, `TC_Default` | 2D 외곽선 없는 깔끔한 컬러 + 부드러운 턱밑/앞머리 그라데이션 + 헤어 엔젤링 밴드 |
| **`ILM` Lightmap** (`T_*_ILM`) | `sRGB=False`, `TC_Masks` | `R`: Specular Mask · `G`: 상시 그림자/AO 임계 · `B`: Specular 강도/재질 ID · `A`: 1D Shadow Ramp 행(Row) 선택 |
| **`1D Shadow Ramp LUT`** | `sRGB=True`, `NoMipmaps`, `Clamp` | 피부·천·금속 등 재질 행별로 그림자 경계 색조·경도 제어 |
| **`Face SDF`** (`T_*_Face_SDF`) | `sRGB=False`, `TC_Grayscale` | 얼굴 그림자 각도 임계값 맵 (`--profile char-anime --sdf` 검증 대상) |
| **`NPR_OutlineNormal`** (Corner Color) | 메시 어트리뷰트 | 위치 병합(Position-Welded) 탄젠트 공간 평균 법선(`0.5 + 0.5n`). 하드 엣지·UV 심에서 인버티드 헐이 갈라지지 않게 보호 |
| **Vertex Color (Outline Weight)** | 메시 버텍스 컬러 | 부위별 아웃라인 두께 배율(눈·입 안쪽·얼굴 내부 `0.0`, 외곽 실루엣 `1.0`) |

---

## 4. 헤어 리본, 아웃라인 & 엔진 이관
- **헤어 청크 리본**: 가닥별 튜브/리본 메시로 세로 루프를 유지하고, 끝단 법선을 구형 프록시 외향으로 정리 + 수직 직선 UV로 엔젤링 하이라이트가 계단 없이 흐르게 한다.
- **앞머리 너머 눈썹/눈 투과**: 엔진에서 눈썹·속눈썹에 Custom Stencil/Depth Bias를 적용해 앞머리 뒤에서도 표정이 읽히게 구성한다.
- **인버티드 헐 아웃라인**:
  - Blender 프리뷰: `Solidify` 외향(Flip Normals, Backfacing 투명, 1.6m 캐릭터 기준 `2~5mm`), `--outline-group`으로 끝단·입 내부 `0` 감쇠.
  - Unreal Engine: `NPR_OutlineNormal`을 디코딩(`n = TBN · (c*2 - 1)`)해 WPO 확장 + 카메라 거리 보정(줌인 시 과두께·줌아웃 시 끊김 방지).
- **Sanity 체크**: `shared/review_sheet.py --check-pbr-maps --profile char-anime --basecolor <BC> [--ilm <ILM>] [--sdf <SDF>]`로 검증한다.
