# Unreal Engine Materials, Shader Weathering & Lookdev (`TA-Surfacer`)

**[3D 기술 참조](../../skills/total/references/3d.md)**의 Stage 4 파츠 재질 정의, 조립·PCG 룩 보정 및 UE 임포트 단계에서 베이크된 3D 에셋 텍스처를 언리얼 엔진 `Substrate` 머티리얼과 부가 VFX에 연결할 때 사용하는 구현 방법론이다. (순수 VFX 전용 셰이더는 **[total-vfx/references/unreal.md](../../skills/total-vfx/references/unreal.md)** 참조)

---

## 1. 심화 PBR 채널의 `Substrate Slab BSDF` 연결 방법론

1. **`SSS (Subsurface Scattering)`**: 피부·잎사귀·반투명 재질은 베이크된 `Thickness` 마스크를 `Substrate Slab`의 **`MFP (Mean Free Path)` / `Subsurface`** 입력에 연결해 얇은 부위(귀, 콧망울, 잎 가장자리)의 빛 투과를 제어한다.
2. **`Anisotropy`**: 헤어 카드(엔젤링)나 헤어라인 금속은 `Substrate Slab`의 **`Anisotropy`** 및 **`Tangent`** 입력에 방향성 맵(또는 스트립 UV 탄젠트)을 연결한다.
3. **`ClearCoat`**: 도장된 메카 장갑, 차량, 젖은 표면은 기본 `Substrate Slab` 위에 코팅용 보조 `Substrate Slab`을 **`Substrate Vertical Layering` (또는 Coat 파라미터)**으로 적층해 하부 재질과 상부 코팅층의 거칠기·법선을 독립 제어한다.

---

## 2. 절차적 3D 표면 웨더링 방법론 (`Curvature` / `AO` / `World-Up`)

3D 에셋의 모서리 마모, 틈새 때, 상단 먼지는 `BaseColor`에 정적으로 굽지 않고 마스터 머티리얼 내부에서 베이크된 지오메트리 마스크로 구동한다.

```hlsl
// 입력: BaseColorTex (sRGB), ORMTex (R=AO, G=Roughness, B=Metallic), CurvatureTex (Non-Color)
float3 baseCol = UseCustomPaint ? lerp(BaseColorTex.rgb, PaintTint.rgb, PaintMask) : BaseColorTex.rgb;
float  ao      = ORMTex.r;
float  rough   = ORMTex.g;
float  metal   = UseCustomPaint ? 0.0 : ORMTex.b; // 도색된 외장 장갑은 유전체(0)에서 출발
float  curv    = CurvatureTex.r;

// 1. 볼록 모서리 마모 (Edge Wear: Curvature 상단 구간에서 도색이 벗겨져 내부 금속 노출 -> 거칠기 감소, 금속성 증가)
float edgeWear = smoothstep(EdgeWearMin, EdgeWearMax, curv) * EdgeWearIntensity;
baseCol = lerp(baseCol, BareMetalColor.rgb, edgeWear);
rough   = lerp(rough, BareMetalRoughness, edgeWear);
metal   = lerp(metal, BareMetalMetallic, edgeWear);

// 2. 오목 틈새 때/그라임 (Cavity Grime: AO 하단 차폐 구간에 오물 축적 -> 명도 감소, 거칠기 증가)
float grime = smoothstep(GrimeAOMax, GrimeAOMin, ao) * GrimeIntensity;
baseCol = lerp(baseCol, GrimeColor.rgb, grime);
rough   = lerp(rough, GrimeRoughness, grime);

// 3. 월드 상단 먼지 (Dynamic World-Up Dust: PixelNormalWS.z를 사용해 팔다리가 회전해도 항상 월드 위쪽에만 안착)
float topDust = saturate(PixelNormalWS.z) * DustIntensity;
baseCol = lerp(baseCol, DustColor.rgb, topDust);
rough   = lerp(rough, DustRoughness, topDust);
```

---

## 3. 스타일라이즈드 아웃라인 & 메시 클리핑 주의사항

- **인버티드 헐 아웃라인 (`Inverted-Hull Outline`)**:
  - 외곽선 패스에서 단순 스무스 메시는 `WorldPositionOffset = VertexNormalWS * OutlineWidth`로 확장한다. 하드 엣지·UV 심에서 선이 갈라지면 [NPR 외곽선](shading-npr-anime.md)의 `NPR_OutlineNormal` 디코딩과 카메라 거리 보정을 적용한다.
  - `Two Sided = true` + `OpacityMask = TwoSidedSign < 0` (뒷면만 렌더링)으로 설정하고, 본체 머티리얼에 디졸브나 클리핑(`clip()`)이 있다면 동일한 마스크 수식을 공유해 아웃라인만 허공에 남지 않게 한다.
- **UV.V 상하 반전 확인**: Blender에서 언랩한 수직 진행 UV(`TexCoord.y`)를 엔진에서 높이 마스크로 쓸 때는 임포트 후 `0`과 `1` 방향이 뒤집혔는지(`TexCoord.y` vs `1.0 - TexCoord.y`) 먼저 확인한다.

---

## 4. 부가 VFX (`VAT` / `MeshDataInterface`) 연동 시 주의사항

1. **`Skeletal / Static MeshDataInterface` 샘플링**: 나이아가라 이미터가 `NiagaraParameterMap`과 `MeshDataInterface`를 통해 스켈레톤 포즈, 소켓 트랜스폼, 표면 법선/속도, 버텍스 컬러를 직접 샘플링하도록 연결한다.
2. **`VAT (Vertex Animation Texture)` 샘플러 보호**: 정점 위치/회전 베이크 텍스처를 `WorldPositionOffset`과 `Normal`에 연결할 때는 인접 프레임·정점 간 보간으로 메시가 찢어지지 않도록 반드시 **무압축 HDR/Vector 포맷 + `Nearest` 필터링 + `MipGenSettings = NoMipmaps`**를 유지한다.
