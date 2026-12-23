# 가이드 기반 리토폴로지 — 연구·구현 제안

> 상태: in-progress · 2026-12-08 · [기능 범위](functional-spec.md). 공개 자산의 실사와 학습 쌍 생성은 로컬에서 검증했다. GPU 학습과 제작 품질은 아직 검증하지 않았다.

## 목표와 경계

기존 스컬프·스캔·로컬 3D 생성기의 고해상도 표면을 상용 생성 API 호출 없이 게임·애니메이션용 저·중폴리로 바꾼다. 최종 목표는 **모션 조건부 토폴로지, 하드서피스 코너 노멀, 텍스처용 UV**다. 고밀도 형상 생성·완전한 오토리깅·텍스처 합성은 범위 밖이다. rig/skin은 조건 생성과 통제된 평가에 사용하며 normal bake는 표현 검수에 사용할 수 있다.

## 접근

기존 작업의 stroke retopo, 템플릿 배치, 자동 리메시 시도는 사용자 보고가 근거이며 소스는 아직 확인하지 않았다. 이 도구들은 다시 만들 대상이 아니라 비교군 또는 재사용 가능한 실행부 후보다. 기존 결과를 대조한 뒤, 고정된 실행부에 정확한 희소 가이드를 넣는 방법으로 모델 탓과 실행부 탓을 분리한다. 정확한 가이드 진단은 학습의 대체가 아니다. 보호할 루프를 입력 표면에 선으로 삽입하고, 조인트 주변은 동일한 둘레 분할을 공유하는 좁은 쿼드 밴드로 구성하는 경로까지 확인한다. 밴드 밖은 특징선/경계에 맞춰 리메시하고 전역 분할 수를 합의한 뒤 재투영한다. 정확한 희소 가이드가 추출기까지 전달됐는데도 보호 루프가 끊기면 추출기 문제다. 오라클은 통과하는데 자동 규칙 가이드만 부족하면, 그 격차가 학습 후보다. 수동 가이드가 느리다면 가이드 입력 UX와 자동화 필요성을 따로 판단한다.

모델은 고해상도 메시 전체를 다시 생성하지 않는다. 캐릭터 연구의 우선 제안은 표면 샘플 그래프에서 **모션 조건부 패치 그래프(경계·인접 관계·루프·밀도)**를 예측하거나 후보 중 순위를 매기는 것이다. 기존 부위 템플릿은 후보 또는 패치 실행 도구이고, 고정된 인간 전체 연결은 가정하지 않는다. 후보가 모두 틀리면 순위 모델로는 해결되지 않으므로 후보 표현을 확장한다. 4-RoSy(90° 회전에 동일한 교차 방향장)와 국소 에지 길이는 보조 채널이다. SQuadGen은 비교군이다. [DiffusionNet](https://github.com/nmwsharp/diffusion-net) 등 소형 인코더 후보는 프로파일링 후 선정한다.

캐릭터를 첫 학습 검증 후보로 둔다. 세 가지 제품 과제와 검증 방법은 [과제별 평가](#세-가지-학습-과제와-평가)에 정리했다. 하드서피스·UV 연구는 별도 표본으로 진행한다.

### 캐릭터의 I/O와 모듈 경계

> 아래는 목표 계약이다. 기존 백엔드가 이 제약과 실패 처리를 기본 보장하지는 않는다.

| 경계 | 전달 데이터 | 제약·실패 정책 |
|---|---|---|
| 표면 | 원본, 정규화 변환, 컴포넌트/면 ID, 열린 경계 | 재메싱·투영 후 원본 대응 유지. 서로 다른 셸을 자동 병합하지 않는다. |
| 의도 | 선: 삼각형 ID·barycentric 경로. 영역: 밀도. 관절: 위치·종류·축·부위·허용 포즈·출처·확신도 | `필수 edge chain/closed loop`와 `흐름 방향`을 구분. 자유 텍스트·VLM은 후보로 취급한다. |
| 제약 → 필드 | 곡선 투영, 누락 마스크, 관절 힌트. 가능한 경우 포즈별 스트레치 | 불확실한 것은 soft 또는 미지정. hard 충돌·예산 안에 정수 해가 없으면 원인과 가이드 ID를 반환한다. |
| 패치 계획 → 추출 | 패치 연결·경계·루프·극점 후보와 각 구역의 예산, 보조 방향장 | 공유 경계의 분할 수를 맞추고 표면에 투영한다. 방향장 정렬로 지정 연결을 대체하지 않는다. |
| 결과 → 검증 | 편집용 polygon mesh, 엔진 삼각화본, 리포트 | 엔진 삼각화 기준 예산과 편집본 루프를 각각 검사한다. 교차·부품 손실·예산 위반을 구분한다. |

### 학습 타깃 (비학습 검증 통과 후)

저폴리의 닫힌 루프·극점·패치 경계 및 인접 관계를 표면 대응과 함께 감독 신호로 쓴다. 방향과 국소 에지 길이는 보조 신호이며, 대응이 모호한 샘플은 제외한다. 같은 형상에 유효한 레이아웃이 여럿이므로 특정 vertex ID를 유일한 정답으로 회귀하지 않는다. **모델은 패치 구조를 예측하고, 추출기는 그 구조를 구체 메시로 실현하고 검증한다.** 여러 후보에 대한 포즈 품질 평가와 관절 정보가 누락된 평가를 별도로 유지한다.

## 원문과 재사용 후보

| 원문 | 확인 결과와 역할 |
|---|---|
| [Tripo P 시리즈](https://www.tripo3d.ai/product-doc/studio/ai-3d-models/p-series-smart-mesh), [Tencent 3.6 발표](https://www.prnewswire.com/news-releases/tencent-launches-hy3d-3-6-to-advance-professional-3d-asset-generation-302952420.html), [Hy3D Retopology API](https://www-sg.tencentcloud.com/document/product/1300/85809) | Tripo의 쿼드/삼각형 지원은 제품 문서 검색 결과 기준. Tencent 3.6은 고해상도 생성/PBR이고 리토폴로지 API 문서는 Polygon 1.5 기반, triangle/quadrilateral와 low/medium/high 설정을 명시한다. 이들 제품의 다운로드 가능한 해당 체크포인트·학습 코드는 확인하지 못했다. 품질을 직접 비교하지 않았다. |
| [Animation-Aware Quadrangulation](https://igl.ethz.ch/projects/animation-aware-quadrangulation/), [Sketch Retopo](https://igl.ethz.ch/projects/sketch-retopo/), [Data-Driven Quadrangulation](https://igl.ethz.ch/projects/ddq/) | 첫 논문은 대응된 포즈의 주 변형방향을 모아 방향장에 반영한다. 나머지는 스케치와 패치 경계 분할 수, 극점 배치가 연결을 제어한다는 근거. [마지막 두 연구의 연결된 구현 배포 약관](https://igl.ethz.ch/projects/sketch-retopo/sketch-retopo-license.html)은 학술기관 내부 비상업 연구로 제한된다. 아이디어와 코드 채택을 구분한다. |
| [QuadWild](https://github.com/nicopietroni/quadwild), [Bi-MDF](https://github.com/cgg-bern/quadwild-bimdf), [QRemeshify](https://github.com/ksami/QRemeshify) | 방향장/특징선 입력의 현실적인 출발점. Bi-MDF에 Gurobi 없이 빌드하는 경로와 Windows/Linux 바이너리가 있다. QRemeshify는 Blender에서 seam/sharp 등으로 흐름을 가이드한다. GPL 배포 조건은 별도 검토한다. 로컬 Blender 5.2.1에 QuadriFlow와 QRemeshify 1.1.0을 확인했다. 설치된 QRemeshify 기본 연산자는 seam을 특징선으로 넘기지만 외부 방향장 입력을 열지 않는다. 백엔드 실행은 미검증. |
| [FlowTopo](https://github.com/EmuCS/FlowTopo), [자체 평가](https://github.com/EmuCS/FlowTopo/blob/main/eval/EVAL.md) | VLM→다중뷰 마스크→표면 측지 거리의 등치선→QRemeshify. 공개 add-on이지만 기본 경로는 유료 Meta API. 보고된 눈·입 에지 방향 점수는 8개 평균 42.5%, 무가이드 QRemeshify 36.0%; 포즈 검증 점수가 아니며 제작자도 닫힌 루프 수 부족과 팔꿈치·무릎 미구현을 명시한다. |
| [SQuadGen 논문](https://arxiv.org/abs/2604.27329), [코드](https://github.com/microsoft/SQuadGen), [weights](https://huggingface.co/microsoft/SQuadGen), [QuadTools](https://github.com/xueyuhanlang/QuadTools4SquadGen) | 입력 표면에 차트 거리장(CDF/DCDF)을 예측해 레이아웃을 추출한다. 코드·체크포인트·전처리/학습·추출 코드 공개. 저장소는 모델/코드 MIT 명시, 종속성/데이터 별도. [논문 §7](https://arxiv.org/html/2604.27329v1#S7)의 약 23만 레이아웃은 주로 Objaverse 삼각형 병합 약 19.4만과 QuadRemesher 결과 약 2.1만이다. 23만 실측 high/low 쌍이나 rigged artist GT가 아니다. SQ-Diffuse 802M에 두 AE를 합쳐 약 1.02B, 논문 학습 16×A100, 구현 안내 Linux/CUDA ≥13/PyTorch ≥2.9.1. `QuadQuality`의 loop simplicity는 편집성 참고 지표다. |
| [TopGen](https://arxiv.org/html/2603.10606v1#S3) | 구조선과 방향을 함께 예측. 공개·별도 라이선스 소스에서 FlowRep·QuadWild로 레이블을 만들고 모델러가 선별했다. 22만 쌍의 배포·라이선스는 미확인. |
| [NeuFrameQ](https://thuliu-yt16.github.io/neuframeq/), [CrossGen](https://arxiv.org/abs/2506.07020) | 각각 방향/크기 분리와 형상/필드 공동 학습 참고. 공식 실행 가능한 학습 코드·weights 미확인. |
| [CrossLift](https://arxiv.org/abs/2605.26062), [NeurCross](https://github.com/QiujieDong/NeurCross) | CrossLift는 2D 힌트를 다중뷰로 표면에 올린다. NeurCross는 범용 가중치가 아니라 형상별 자기지도 최적화다. |
| [MeshAnything V2](https://github.com/buaacyw/MeshAnythingV2) | 삼각형 최대 1,600면. 모델·학습 코드·일부 데이터 공개. [코드 LICENSE](https://github.com/buaacyw/MeshAnythingV2/blob/main/LICENSE.txt)는 비상업, [HF 모델 카드](https://huggingface.co/Yiwen-ntu/MeshAnythingV2)는 MIT 표기. |
| [BPT](https://github.com/Tencent-Hunyuan/bpt), [Tencent PolyGen 기술 보고](https://arxiv.org/abs/2509.12815) | BPT는 8k급 point-conditioned inference와 가중치 공개, 학습 미공개. [HF 표기](https://huggingface.co/whaohan/bpt)와 [Tencent 코드 Notice](https://github.com/Tencent-Hunyuan/bpt/blob/main/Notice)를 각각 확인할 것. 공개 BPT를 Polygon 1.5와 동일시하지 않는다. |
| [QuadGPT](https://arxiv.org/abs/2509.21420), [QuadLink](https://github.com/Graphic-Kiliani/QuadLink), [Meshy T2](https://github.com/meshy-dev/meshy-t2) | 직접 connectivity 생성 참고. QuadGPT 공개 가중치 미확인. QuadLink 저장소는 Tri-to-Quad만 공개. Meshy T2는 공개 예고 단계. |

## 데이터 전략

> 배포·권리 표기는 원문 페이지와 파일 목록 기준이다. VRM 메타데이터 또는 Blender로 실제 확인한 항목은 해당 표본에 별도로 표시했다.

### 데이터의 역할

1. **실험용 골드셋:** [제작 품질 하한](functional-spec.md#수용-기준)과 사용권을 충족하는 제작급 high+low+rig에서 루프·극점·실제 포즈의 품질을 검사한 뒤 채택한다. glTF/GLB 전달본은 원본 쿼드 정답으로 취급하지 않는다. [Blender Human Base Meshes](https://download.blender.org/demo/asset-bundles/human-base-meshes/)와 [Quaternius](https://quaternius.com/packs/universalbasecharacters.html)는 출처 조사 기록이지 승인된 골드셋이 아니다.
2. **학습 입력 합성:** artist low를 subdivide해 모양을 만들고 independent isotropic remesh 혹은 surface resampling으로 기존 에지 흐름 흔적을 지운다. 실제 타깃과 연결되는 스킨/포즈/경계 대응은 별도 보존한다. 적절한 경우에만 작은 스컬프 디테일·스캔 노이즈·밀도 변화 가공. 같은 asset family/원본, 부분 패치, 여러 포즈와 LOD, 모든 augmentation을 하나의 split에 넣고 분리 후 증강한다. 손가락·눈꺼풀·의상처럼 가까운 다른 셸이 최근접으로 잘못 매칭되지 않는지 검사한다. 실제 스컬프/생성 high-poly 평가셋을 별도로 유지한다.
3. **확장:** SQuadGen/QuadTools는 일반 레이아웃·루프 사전학습 후보. [Articulation-XL2.0](https://huggingface.co/datasets/Seed3D/Articulation-XL2.0)은 48k+ rig/skin 계열이며 카드상 CC BY 4.0, 메시/조인트/스킨 등의 메타데이터가 있다. [UniRig](https://github.com/VAST-AI-Research/UniRig)나 RigNet은 rig 힌트/비교 경로이며 quad GT가 아니다. 스켈레톤만으로 실제 축·range of motion·종류를 확정하지 않는다. 기계 부착물의 가동도 적격 제작급 파츠에 기록하며 대역 모델로 검증하지 않는다. [PartNet-Mobility](https://huggingface.co/datasets/sapien-sim/PartNetMobility)는 승인제·비상업 연구 조건이다.

### 출처·권리와 표본 후보

4. **권리와 출처:** [Objaverse-XL](https://huggingface.co/datasets/allenai/objaverse-xl)은 집합 ODC-By와 개별 권리가 다르다. 데이터별 원본 URL·작성자·라이선스·허용 용도·해시·가공/분할 버전·원본 가족 ID를 보존한다. 공개 repo, 체크포인트, 원본 자산의 약관은 각각 확인한다. 출처 또는 상업 학습/배포 가능성이 불확실한 자료는 본 학습셋에서 분리한다.
5. **미승인 페어와 스타일 조사:** [BlendSwap 얼굴](https://blendswap.com/blend/6866)은 게시 페이지상 CC0이고 스컬프와 2,468면 retopo를 명시한다. [BlendSwap 손](https://blendswap.com/blend/15887)도 게시 페이지상 CC0이고 스컬프와 약 3천 삼각형의 리토폴로지를 명시한다. 면수 표기만으로 원본 쿼드 비율을 알 수는 없다. [Snow](https://studio.blender.org/characters/snow/v2/)와 [Rain](https://studio.blender.org/characters/rain/v4/)은 리그 구성 조사 출처다. [Rig-XL/VRoid](https://huggingface.co/VAST-AI/UniRig/tree/main/data/rigxl)는 자산 발견용 인덱스다. 이 목록으로 제작급 평가나 학습 사용이 승인되지는 않는다.
6. **공식 MMD:** [원신 배포 예](https://www.aplaybox.com/details/model/NCDSnxVq0Bcm)는 상업·재배포·영상 제작 외 사용을 제한한다. 2026-12-08 현재 [젠레스 존 제로 공식 Aplaybox 모델 목록](https://www.aplaybox.com/u/352588796/model)의 공개 게시물 79건을 확인했다. 79건 모두 영상 제작 외 사용·상업·재배포를 제한하고, 게시일 기준 2026-09-09 이후의 [菲欧妮](https://www.aplaybox.com/details/model/ruG9HuID3O8q) 등 5건만 설명문에 AI 모델 학습·생성형 AI 데이터셋 사용 금지를 별도로 명시한다. 나머지 74건은 별도 AI 문구가 없으나 영상 제작 외 사용 제한은 동일하다. 게임 내부 자산이나 다운로드 압축파일 속 약관을 전수 확인한 것은 아니다. 해당 배포물을 학습·리토폴로지 평가셋에 넣기 전에 별도 허가를 확인한다. [PMX](https://github.com/dskjal/OpenMMD/blob/main/docs/specification/pmx2.1-specification.md#surface)의 삼각형에서 복구한 쿼드 경계는 원본이 아닌 추정 라벨이다.

### 서브컬처 우선 표본

기존 Snow·Sprite는 전처리 형식 연구 기록이다. 아래 표는 발굴 후보 정보이며 제작급 캐릭터 검증의 채택 목록이 아니다. 목표 도메인의 수집은 애니풍 리깅·UV 표본, 편집용 바디 구조, 판타지·도시 소품을 분리한다.

| 출처 | 확인한 범위 | 학습 역할 |
|---|---|---|
| [Broadside](https://broadside2037.com/free-3d-anime-characters) · [권리 분류](https://broadside2037.com/licence) | 공개 CC0 표기 1,754종. Virgil #43, Totem #5563, Abioye #5706의 VRM JSON을 실제 읽어 CC0, 스킨 67본, UV, 표정 그룹 17개, 삼각형만 사용함을 확인했다. Virgil 원본의 위치 델타를 검사한 결과 시선 모프 4개는 유한했으나 깜빡임 등 타깃 13개에 비유한 정점 값이 있어 표정 정답 채택을 보류했다. 컬렉션은 동일 리그와 비율을 공유한다. | 모션·UV 및 외관 대표 표본. 1,754개를 독립 바디 구조나 원본 쿼드 라벨로 세지 않는다. |
| [Tiby](https://opengameart.org/content/tiby-3d-rigged-model) | CC0 `.blend` 3종. Blender 실사에서 바디 908면 중 876쿼드, 894 정점 웨이트와 UV를 확인했다. 바디 면 연결 해시가 모두 같고 표정 shape key는 없다. 실사 근거는 `runs/stylized-probe/tiby.json`. | 편집 메시가 있는 치비 바디 **1개 가족**. 표정이나 원신급 캐릭터 다양성의 근거는 아니다. |
| [VRoid Studio CC0 샘플 모음](https://opengameart.org/content/vroid-studio-cc0-models), [PAniC-3D](https://github.com/ShuhongChen/vroid-dataset), [CharacterGen](https://github.com/zjp-shadow/CharacterGen), [StdGEN](https://github.com/hyz317/StdGEN) | 첫 링크는 CC0라고 표기된 특정 옛 VRoid 샘플의 재배포 페이지다. 실사한 `AvatarSample_E.vrm`에는 제작자 VRoid Project와 상업·수정·재배포 허용 조건이 있지만 내장 라이선스 이름은 `Other`였다. 원발행의 CC0 범위와 대조해서 채택한다. 나머지는 논문용 VRoid 경로다. CharacterGen·StdGEN은 원본 VRM 일괄 재배포가 불가하다고 명시한다. | VRoid Hub 전체를 오픈 학습셋으로 취급하지 않는다. 논문 수록·다운로드 가능성과 자산별 사용권은 별개다. |
| [Quaternius Fantasy Props MegaKit](https://quaternius.com/packs/fantasypropsmegakit.html), [KayKit Dungeon](https://kaylousberg.itch.io/kaykit-dungeon-remastered), [KayKit City Builder Bits](https://kaylousberg.itch.io/city-builder-bits), [GamePip Street & City Props](https://gamepip.itch.io/low-poly-street-city-props-pack-30-assets-free-cc0) | 제작자 페이지에서 CC0를 확인했다. Quaternius·KayKit의 일부 묶음과 편집 `.blend`는 별도 판이므로 무료 전달용 파일과 구분한다. GamePip은 현대 도시 프롭 30종의 전달용 포맷이다. | 판타지·도시 소품의 절개와 저폴리 배치 후보. 평면·원통·곡면 코너 노멀과 high/low 페어는 파일 실사 후 라벨링한다. |

## 캐릭터 파츠 구성과 조립

대상은 [3ho-pi-settings의 `character-anime` 트랙](https://github.com/3Hoo/3ho-pi-settings/blob/36c41b8/skills/game-asset-pipeline/3d-pipeline/tracks/character-anime.md)이다. 해당 트랙의 Step 0은 에셋 전체를 리메시하기 전에 파츠 분해표, 결합 방식, `owner`/`mate`, 검수 게이트를 확정한다. 모델 출력은 이 분해표의 **초안**이며 승인된 파츠·앵커·예산은 덮어쓰지 않는다. 정지 형상만으로 판단할 수 없는 개구, 안구 방식, 복장 교체 여부는 후보와 불확실성으로 전달한다.

| 파츠 | 학습해 제안할 결정 | 실행부가 만들거나 검증할 것 |
|---|---|---|
| 몸·얼굴·손·입 | 동작 조건별 보호 루프·극점·패치 연결·밀도, 눈/입 개구의 경계 | 기존 좋은 템플릿의 보존 또는 구조 제안 실현. 입력에 입 안/치아/혀 등 표면이 없으면 별도 파츠 생성 요청으로 남김. 같은 피부 필드로 굽힘·깜빡임·턱 열림 비교. |
| 밀착복·스커트·외투 | 밀착 통합/독립 쉘/강체 부착 분류, 패널·솔기·큼직한 접힘의 경계, 숨김 영역·층 순서, 리그 및 충돌 앵커 | 이음새의 소유자와 접촉 허용 영역을 기록. 교체 가능한 의상은 피부 원본을 보존하고 가림 마스크를 별도로 관리. 개구·두께·밑단을 보존하고 스킨·보조 본/콜라이더 인계, 팔 들기·다리 들기·비틀기에서 관통·틈 검증. 레스트에서 접촉한다는 이유로 *파츠 쌍 전체*를 무시하지 않음. |
| 눈·속눈썹·눈꺼풀 | **곡면 패치+UV 시선 이동** vs **눈 모양의 다층 카드** vs 기하 안구/혼합형, 눈 틈·홍채/하이라이트/속눈썹 경계와 레이어별 의도 | 랜드마크와 닫힘 궤적으로 피팅. 곡면은 gaze 범위·UV 마스크/잘림 정책을, 카드는 레이어 순서·깊이·오클루전/마스크와 실루엣을 검사. 형식과 무관하게 `look_x`·`look_y`·`blink` 등 공통 의미 제어를 내보낸다. 3/4·측면, 눈 감김과 극단 시선을 조합해 NPR 아웃라인까지 확인. |
| 헤어·액세서리 | 리본/튜브/카드, 스트립 UV, 부위별 노멀과 소켓/동작 소유권 | 두피·눈/얼굴 간섭·경계, 독립 리그 슬롯, 소켓 및 ROM 검증. 기계 부속은 기존 제작 트랙에 연결. |

**조립 입출력 후보:** 컨셉과 승인된 파츠 분해표, 중립 좌표계의 파츠별 또는 붙은 하이폴리, 목표 예산·카메라, 선택적 스켈레톤/모션·랜드마크·표정. 결과는 원본과 대응하는 파츠 ID, 경계·레이어·`owner`/`mate`·부착 본, `Face/Hair/Body_Cloth/Glass` 등의 UV/재질 도메인, 공유 스켈레톤의 가이드, 표현별 제어 바인딩, 진단 리포트를 가진 편집 가능 조립 씬이다. `$ASSET_PATH/{asset}/parts/`와 `assembly/`를 주 인계 지점으로 두고 `rig/`, `export/`, `review/`는 기존 파이프라인에 맡긴다. 곡면/카드 눈은 같은 논리 제어를 사용하더라도 Blender의 재질 애니메이션·가시성 키가 FBX/glTF에서 동일하게 재생된다고 가정하지 않는다. 엔진 프로파일에서 재질 파라미터/마스크·모프·본의 바인딩을 별도 검증한다. [Epic의 모듈러 캐릭터 문서](https://dev.epicgames.com/documentation/unreal-engine/working-with-modular-characters-in-unreal-engine)는 모프나 자식 파츠 물리가 필요한 경우 일괄 머지·Leader Pose 각각의 제약을 보여준다. 엔진 방식은 구현 시 실제 편집기에서 검증한다.

**데이터와 평가:** 검색에서 확인한 [StdGEN](https://stdgen.github.io/)의 분리 메시와 [GarmentCodeData](https://igl.ethz.ch/projects/GarmentCodeData/)의 의상 패턴/드레이프는 방법·후보 자료다. 눈 표현·표정·접합의 편집 정답이나 학습용 권리를 입증하지 않는다. 먼저 제작 품질과 사용권이 확인된 캐릭터에 파츠별 작동과 제약을 수동 라벨링한다. 원본 편집 토폴로지가 없는 VRM은 필요한 라벨만 쓰며, 원본 쿼드 정답으로 취급하지 않는다. 같은 표면에도 올바른 구조가 여러 개일 수 있으므로 복원 오차 하나로 평가하지 않는다.

- **자산 등록 게이트:** 사용권을 확인한 실제 제작급 에셋의 정면·3/4·측면, 얼굴/눈·의상 클로즈업 및 동작 레퍼런스를 ZZZ급 상용 제작 완성도와 비교해 승인한 뒤 검증에 사용한다. 스타일만 비슷한 자산, 조잡한 기본 메시, 대역 씬은 제작·스모크·벤치마크·데모에서 모두 제외한다. 부위 테스트에서도 승인된 자산의 실제 부위를 사용한다. 품질 또는 권리 확인이 불가능하면 해당 검증을 대기 처리한다.
- **개인 벤치마크:** 등록을 통과한 에셋으로만 실행하며 학습·튜닝·모델 선정과 분리한다. 공식 ZZZ 공개 시각 자료는 품질 비교에 참고한다. 개인 비교 결과는 외부 게시하지 않으며, ZZZ 원본 메시의 실행은 별도 평가 허가 확인 전 보류한다.
- **검증 순서:** 먼저 입력 의도와 파츠별 매니폴드·허용 개구·예산 → 눈/의상 평가 포즈와 시점 → 파츠 전체 이음·실루엣 → Blender 라운드트립 및 실제 Unreal 검증 순으로 확대한다. 로컬 체크가 통과해도 rig·머티리얼·모프 바인딩의 엔진 호환을 주장하지 않는다.

## 캐릭터 최소 반증 실험

### 1. 기존 구현의 재사용 경계와 추출기 판정

[대표 사례 확보](functional-spec.md#미해결-질문) 뒤 기존 stroke·template 구현의 입력과 출력 계약을 확인한다. UI 밖에서 패치/경계 제안을 넣고 결과의 루프·예산·실패를 검사할 수 있으면 실행부로 우선 사용한다. 불가능하면 기존 도구는 수동 비교군으로 기록하고, 가능한 공개 백엔드로 같은 가이드를 검증한다. 기존 도구를 재구현하지 않는다.

적격 캐릭터에서 팔꿈치·무릎의 굽힘과 몸통 연결부를 택한다. 단순한 부위라도 별도 대역 메시를 만들지 않는다. 사람이 즉석에서 그리는 선 대신, 정답 데이터에서 추출한 **희소 오라클**(정확한 중심, 일부 루프·경계)만 준다. 전체 정답 메시의 정점·연결은 넣지 않는다. 이 힌트가 추출기까지 전달됐는데도 연속 루프·폴리곤 예산·포즈 품질을 동시에 못 맞추면 **현재 추출기 경로로 충분하다는 가설**은 기각한다. 패치 밴드·공유 경계 분할부터 손보고 학습은 보류한다.

절대 조건은 hard 선과 같은 컴포넌트의 연속 chain/닫힌 loop, 새로운 구멍·병합·비매니폴드·반전·비의도 교차 없음이다. 예산·표면 편차 허용치를 먼저 고정한다. neutral/실사용 굽힘/꼬임에서 고정된 reference skin field를 표면 대응으로 샘플링해 각 오토리그의 차이가 아니라 토폴로지 효과를 측정한다.

### 2. 가이드 격차와 학습 가치 판정

1단계를 통과하면 동일한 가이드 지원 백엔드로 **무가이드 / 자동 규칙 / 희소 사람 가이드 / 오라클**을 비교한다. 사용 가능한 기존 stroke/template 도구, Blender QuadriFlow와 아티스트 메시를 기준으로 둔다. 품질·권리 확인을 마친 독립 에셋 **8–12개**를 예비 표본으로 제안한다. 승인된 제작 메시의 표면 재샘플링과 실제 고해상도 입력의 결과는 분리 보고하고, 기본 도형 대역은 쓰지 않는다. 틀린·누락된 가이드도 같은 에셋에서 검증한다. SQuadGen은 별도 비교군이며 설치가 첫 실험의 선행 조건은 아니다.

포즈별 관절 교차·뒤집힘·실루엣 편차, 루프 연속성과 극점 위치, 통과까지 수정 시간을 비교한다. 사람 가이드 조건은 **가이드 작성+실패 복구+수정 시간**으로 계산하며 오라클에는 사람 작업시간을 배정하지 않는다. 동일 편집 과제의 순서를 섞고 방법명을 가린 평가자를 둔다. 규칙이 이미 해결하는 단일 부위는 학습 성능을 판단하는 근거로 삼지 않는다. 모션이 바뀔 때 패치 연결과 예산이 달라져야 하는 사례로 소형 모델을 검증하고, 변형·작업시간이 개선되지 않으면 확대하지 않는다. 개선 기준은 측정 노이즈를 확인한 뒤 학습 전에 고정한다.

### 실행 환경

Windows RTX 5070 Ti 16GB는 Blender·CPU 추출·리뷰, Linux RTX 3090 24GB는 GPU 실험. 공통 32GB RAM이므로 데이터는 asset별 샤드로 읽고 대형 NPZ를 일괄 메모리에 적재하지 않는다. 장비는 독립; 동일한 manifest/hash·환경 버전·아티팩트를 승인된 방법으로 옮긴다. CUDA 드라이버/확장 호환, 실제 학습 VRAM/step time을 먼저 프로파일링한다. 세션 12시간 경계 전 종료, optimizer/scheduler/RNG와 평가 manifest를 갖춘 재개 체크포인트를 검증한다. 두 GPU의 VRAM을 합산하지 않는다.

## 결정 사항

### 표면과 추출기를 먼저 검증하고, 필요한 의도만 학습

- **Status**: proposed. 독립 설계와 공개 근거 비교 완료. 모델·추출기 동작과 성능은 미검증.
- **Context**: Claude Opus 5.5는 관절 루프와 방향장을 분리한 작은 predictor + 제약 기반 리메셔를 제안했다. Gemini 4 Neon은 SQuadGen의 AE 동결, 802M diffusion에 가이드 어댑터를 붙이고 CDF에서 여러 후보를 추출하는 안을 제안했다. 둘 다 하이폴리 형상은 주어지고, 연결 구조는 제약과 추출기가 책임져야 한다는 데 독립적으로 수렴했다. 공통으로 빠뜨리기 쉬운 부분은 이미지/의미 조건 성공, 에지 방향 정렬, 원하는 닫힌 루프 존재, 실제 포즈 품질이 서로 다른 검증이라는 점이다.
- **Decision**: Claude 안의 단계 순서를 기본으로 한다. 희소 오라클로 먼저 추출기를 검증한 뒤, 같은 백엔드에서 무가이드·규칙·희소 사람 가이드를 비교해 학습이 개선할 여지를 찾는다. 일반 quad patch가 보호 밴드를 보존하지 못하면 첫 실험의 직접 구성 밴드와 경계 분할을 평가한다. SQuadGen은 비교군 및 편집성 라벨 참고다. LoRA는 학습 파라미터만 줄일 뿐 백본 활성화·공개 추출기 수정 비용을 없애지 못하고, 해당 24GB에서 실측도 없다. 1차안으로 채택하지 않는다. 직접 low–mid-poly 생성은 기존 입력 표면 유지나 hard 제약 검증을 어렵게 하므로 후순위로 둔다. 이후 필요하면 SQuadGen 재현과 domain adapter를 별도 가설로 평가한다.
- **Consequences**: 정답 가이드에서 실패하는 이유를 모델을 학습하기 전 분리할 수 있다. ML 없이 유용한 도구가 나올 수도 있고, ML이 추가로 개선할 부분을 좁힐 수 있다. 반면 제약을 보존하는 패치 연결, 다양한 관절 부위의 데이터 권리와 real-high 일반화는 별도 비용이다. 코드·weights·데이터 공개 상태만 확인했고, 상용 제품과 동급이라는 결론은 내릴 수 없다.

## 세 가지 학습 과제와 평가

| 과제 | 모델이 선택하는 것 | 검증 |
|---|---|---|
| 모션과 연결 | 바디 관절의 변형 궤적·스킨 변화나 얼굴의 blink/jaw/smile 등 대응 표면 시퀀스 → 루프·극점·인접 패치와 분할 예산 | 같은 rest 형상에서 모션만 바꾼 대조쌍. 고정한 추출기에서 기존 stroke/template과 비교한다. 한 제작급 캐릭터의 팔꿈치 결과를 눈·손가락·비인간 생물로 일반화하지 않는다. |
| 하드서피스 표현 | 표면 영역과 경계 유형, 실제 지오메트리로 남길 디테일, 코너 노멀로 표현할 변화 | 고정 삼각형·분할 정점 예산에서 여러 카메라 각도·회전 조명의 실루엣과 하이라이트를 비교. 평면/원통/구형의 해석적 노멀과 normal-aware simplification을 기준으로 한다. |
| UV 절개 | 연결된 low mesh 위의 절개 경로와 차트 의도. 하드 에지·재질·로고 위치·허용 대칭 등은 각각 별도 입력 | 같은 low에 Blender Smart UV, 표준 charting, 학습 seam을 각각 적용. 뒤집힘·의도하지 않은 겹침·왜곡·padding·섬 수·실제 텍스처링 수정 시간을 비교한다. 정답 low와 예측 low를 모두 넣어 입력 오류 전파를 확인한다. |

- **모션의 가시성 한계:** rest 메시 하나만으로 의도한 동작은 유일하지 않다. 모션·리그·컨트롤·표정이 없으면 추정하되 불확실성을 알려야 한다. 입 안이나 눈꺼풀처럼 입력에 없는 표면을 생성·분리하는 것은 기본 리토폴로지와 다른 작업이다.
- **노멀의 표현 한계:** [Blender custom split normal](https://docs.blender.org/manual/en/latest/modeling/meshes/editing/mesh/normals.html)은 정점 위치가 아니라 face corner에 속한다. 원통축에서 수직으로 뻗는 방향, 구 중심의 방사 방향, 평면의 일정 방향은 해석적 시작점이다. 노멀은 하이라이트를 바꾸지만 실루엣·간극의 실제 형상은 못 만든다. [속성 포함 QEM](https://hhoppe.com/proj/newqem/)과 [meshoptimizer](https://github.com/zeux/meshoptimizer)는 기준선이다. [Appearance-Driven Simplification](https://arxiv.org/abs/2104.03989)은 지오메트리와 셰이딩을 렌더 비교로 공동 최적화한 선행 연구다. [ABC CAD](https://deep-geometry.github.io/abc-dataset/)는 수학적 표면/노멀 데이터이지 아티스트 스타일 노멀의 정답이 아니다.
- **UV 선행 연구:** [Blender Smart UV](https://docs.blender.org/manual/en/latest/modeling/meshes/editing/uv.html#smart-uv-project)는 면 각도와 투영 규칙이며 [QuadriFlow](https://docs.blender.org/manual/en/latest/modeling/meshes/retopology.html#quad)는 수치 알고리즘이다. [Tencent SeamGPT](https://arxiv.org/html/2509.12815v1#S7)는 seam을 학습하고 펼치기는 표준 알고리즘에 맡긴다. [ArtUV](https://chenyg59.github.io/ArtUV/)는 펼친 UV의 편집성을 개선한다. [SeamFlow](https://meshy-dev.github.io/seamflow/)의 체크포인트 파일은 HF에 있으나 실행 코드·라이선스 조합은 확인하지 못했다. [MeshTailor 비공식 코드](https://github.com/Xinghan-Wang/meshtailor)·[가중치](https://huggingface.co/XingHan-WANG/meshtailor)는 의상 분야의 참고다. 첫 연구는 절개 연결 예측과 기존 flatten/pack(Blender 또는 [xatlas](https://github.com/jpcy/xatlas)) 분리다.
- **작은 골드셋:** 공개 high/low 페어가 부족해도 공개 artist low의 코너 노멀·UV/리그를 유지하고 에지 흔적이 없는 high 입력을 합성할 수 있다. 원본 고해상도 메시·포즈 대응을 확보한 작은 subset은 독립 평가에 남긴다. 기존 [Blender Studio Sprite](https://studio.blender.org/characters/sprite/v1/) 실사는 원본 구조와 리그를 확인한 기록이다. 실제 high/low 쌍과 제작 품질 하한을 확인하지 않았으므로 독립 평가에 등록하지 않는다. 세 과제에 모두 완전한 라벨이 있는 자산을 강제하지 않고, 과제별로 필요한 정답을 따로 확보한다.

기존 Arena의 채택안은 가이드와 추출 검증에 적용한다. 모션에 따른 구조 변화, 노멀·지오메트리의 예산 배분, 의미 있는 UV 절개를 모델이 결정한다는 확장 제안은 위 비교로 따로 평가한다. 기존 구현 경계를 확인하기 전에는 재사용 규모나 지원 범주를 확정하지 않는다.

## 작업 분할

<!-- task:T1:start -->
### T1: 토폴로지 연구·Arena

상태: done. 공개 논문·코드·데이터 확인과 독립 제안 비교를 완료했다. [결정 사항](#결정-사항)에 근거를 보존한다.
<!-- task:T1:end -->

<!-- task:T2:start -->
### T2: 공개 자산 실사와 학습 쌍

상태: done. [실행 계약·검증](tasks/T2.md). 원본 체크섬을 고정한 공개 표본을 Blender에서 열어 연결이 없는 점 샘플과 관절 힌트, 원본 저폴리·합성 변형 타깃을 분리했다.
<!-- task:T2:end -->

<!-- task:T3:start -->
### T3: 캐릭터 조립 계약과 평가 자산 적격성

상태: blocked (제작급 평가 자산 확보 전). [계약·후보 조사](tasks/T3.md). 조립 및 제작 파이프라인 인계 계획을 문서화했다. 적격하지 않은 기존 기본 메시 평가 결과는 3D 검증에서 제외한다.
<!-- task:T3:end -->

<!-- task:T4:start -->
### T4: 제작급 캐릭터 원본 확보

상태: in-progress. [선별 결과와 확보 조건](tasks/T4.md). CC0 Akane PC 원본을 확보하고 Blender로 원본 쿼드·눈 레이어와 지오메트리 모프·의상 파츠를 실사했다. 전체 생산 품질을 승인한 평가 및 학습 에셋은 아직 0건이다.
<!-- task:T4:end -->

후속 후보: 원본 검수에 통과한 캐릭터의 눈 방식·레이어 의상을 실제 포즈에 라벨링한다. 파츠 계약이 통과하면 조립 입출력 구현과 편집기 검증을 시작한다. 적격 자산이 없으면 3D 비교를 시작하지 않는다.

## As-built

[T2 표본](tasks/T2.md)은 2개 캐릭터 가족과 3개 관절 케이스의 데이터 생성·재현 증거다. 원래 소스 폴리곤은 유지하고, 입력에는 랜덤 표면 샘플과 추론 때 줄 수 있는 가이드만 넣는다. Rig-XL의 16,641개는 다운로드 후보 인덱스다. 개별 권리·원본 쿼드·리그를 판정하지 않았으므로 학습 가능 수에 더하지 않는다. [T3](tasks/T3.md)는 조립 계약과 자료 후보의 적격성을 기록한다. 제작급 Blender/Unreal 조립 검증, AI 학습과 실제 런타임 조립은 아직 없다.
