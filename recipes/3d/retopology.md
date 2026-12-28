# Retopology Recipes (`TA-Modeler`)

감면 후보는 [정적 메시 진단](../../packages/total-retopo/README.md#static-mesh-audit)으로 오브젝트별 삼각형·면적 0·비인접 교차 후보를 비교할 수 있다. 열린 가장자리 수나 예산만으로 판정하지 않는다.

Stage 1 하이폴리(`.glb`/`.obj`/`.blend`/`.fbx`)를 게임용 쿼드 로우·미드폴리로 변환할 때의 **`total-retopo`(OpenClare `GPL-3.0` 프로세스 격리 CLI + Blender 헤드리스)** 라우팅과, VLM 가이드 정제·수동 `stroke_retopo` 후보정 지침이다.

- `total-retopo` 패키지와 CLI 사용: `packages/total-retopo/` (`retopo_asset`, `total-retopo run`)
- 재사용할 UV가 없거나 리토폴로지로 기존 UV를 잃은 파츠는 Stage 3([baking-pbr.md](baking-pbr.md)) 전 `xatlas` UV 언랩·패킹을 기본으로 사용한다(AI 고밀도 메시에 Blender `smart_project` 금지).

---

## 0. AI 생성 메시 사전 위생 & OpenClare 실측 가드레일

- **사전 위생 (`total_retopo.hygiene.run_hygiene`)**: 용접(`weld_dist=1e-4`), 미세 부유 파편 제거(`min_comp_ratio=0.005`), 삼각화, 삼각형 상한 캡(`cap_tris=100000`), 법선 통일을 선행한다.
- **`--symmetry x` 타임아웃 폴백 규칙**: OpenClare의 `--symmetry x`는 완전히 대칭인 정준 헤드/유기체에서는 고품질을 내지만, 오픈 경계나 비대칭 AI 삼각형(`body`, `head_ai`, `cloth`)에서는 X=0 반쪽 절단이 양자화 병목(`>150~240s`)을 유발할 수 있다. 따라서 **기본값은 미대칭(`symmetry=None`)**으로 두고, 대칭 적용 시 반드시 타임아웃 후 미대칭 자동 폴백(`fallback_nosym_on_timeout=True`)을 켠다.
- **`--method integer-grid`는 `Guides`를 무시함 (중요)**: OpenClare 내부 `IntegerGrid` 체인은 `--curves`, `--density`, `--groups`, `--poles`를 일체 읽지 않고 버린다. 가이드 커브·밀도·세그먼트 그룹을 쓸 때는 반드시 기본 `quad-layout` 체인(`method=None`)으로 실행하고, stdout에서 `the integer-grid chain did the job` / `guides 0 edges` / `faces across a border > 0` 여부를 자동 검수한다.
- **이중 셸 `thin_shell` (`cloth`/망토/깃발/나뭇잎) 표준 해법**: AI가 생성한 극박 이중 셸에 `--density`·`--quads-around`를 억지로 걸어도 안/겉 겹침 때문에 테두리(카라·밑단)가 톱니처럼 손실된다. 반드시 **`extract_outer_shell`(방사 법선·상단 필터 + ear 제거) → OpenClare `organic` → 필요 시 Blender `Solidify(use_even_offset=False)`** 순으로 처리한다. (`use_even_offset=True`는 예각 트임에서 스파이크를 유발하므로 금지한다.)
- **오픈 소켓 접합 (`socket_collar`, 기본 `N=16` 정점)**: 목·팔꿈치 등 `owner/mate` 오픈 링은 OpenClare 출력(`M`정점) 후 `adapt_socket_collar`로 `0.0mm` 오차·100% 쿼드 접합한다. 원시 경계 정점 수 `M > 2*N`이면 목 부근 `--density`를 낮추거나 `smooth_next_ring` 1링 완화로 접힘을 방지한다.
- **Seam / Hard Edge 지정과 폴백**: `--curves`에 `closed`/`free`/`sharp`를 지정하면 `--creases-out`으로 하드 엣지를 넘길 수 있고, `--groups`를 주면 결과 `<stem>.groups`가 출력된다. 단 오픈 예각 팁이 많아 `quad-layout`이 `integer-grid`로 폴백한 경우(`guides 0 edges` 또는 `faces across a border > 0`), 리토포 후 Blender `Mark Seam` / `Mark Sharp` 또는 `xatlas`로 후처리한다.

---

## 1. 파츠 7종 → 기하 프로파일 5종 라우팅 매트릭스

| 파츠 유형 (3D 파이프라인) | `total-retopo` 프로파일 | 기본 설정 / 핵심 후처리 | 주의 / 폴백 |
| :--- | :--- | :--- | :--- |
| **`head` (정준 / AI 헤드)** | `deform_socket` | OpenClare `animation` (+ 눈/입 VLM 가이드, 목 `--density` 하향) + `socket_collar(min_z, 16v)` | 비대칭 AI 헤드는 `symmetry=None` 기본 (`symmetry="x"` 시 타임아웃 폴백) |
| **`body/arm/leg` (바디·관절)** | `deform_socket` | OpenClare `animation` 또는 `organic` (미대칭 기본, 관절 굴곡 루프) + `socket_collar(max_z, 16v)` | VLM 관절 루프가 폴백되면 `preset="organic"` 또는 `stroke_retopo` 후보정 |
| **`cloth` / 망토·리본·깃발·잎** | `thin_shell` | `extract_outer_shell` → OpenClare `organic` → 게임 양면 머티리얼 또는 `Solidify(even=False)` | 이중 셸 직접 리토포(`--density`만 의존) 지양 |
| **`prop/hard` (기계·차량·소품)** | `hard_surface` | `hygiene`(용접+소컴포넌트 정리) → OpenClare `hard-surface --crease-angle 30` | 다중 셸 겹침이 심하면 사전 파츠 분리 |
| **`prop/organic`** | `organic_hybrid` | OpenClare `organic` (완전 대칭 폐곡면만 선택 `--symmetry x`) | 단순 폐곡면은 빠르게 수렴 |
| **`prop/hybrid` (AI 다중 복합)** | `organic_hybrid` | **`organic` 프리셋** 사용 | `hard-surface` 프리셋은 얇은 망토/소파츠 탈락(`boxed`) 위험 높음 |
| **`arch/env` (건축·배경 원경)** | `static_lod` | **Blender `Collapse Decimate`** (`1~2초`, 실루엣 `H<0.01` 보존) | 서브디비전/근접 하드서피스 Hero만 `hard_surface` |

---

## 2. Artist-Level VLM 가이드 정제 루프 (`total_retopo.guides`)

자동 1-shot 결과가 변형 품질(눈·입 동심 루프, 어깨·팔꿈치·사타구니·무릎 굴곡 링, 목 칼라 밀도)을 만족하지 못할 때만 VLM 가이드 루프를 기동한다:
1. **렌더 확인**: 정면/3/4/관절 확대 와이어프레임 시트(`wire_render`)를 생성해 VLM으로 눈·입·관절 흐름과 폴(3/5-valence) 위치를 점검한다.
2. **가이드 투영 (`project_surface_guides`, `write_density_file`)**:
   - 얼굴: `eye_L`, `eye_R`, `mouth`, `face_mask` (`ray_ellipse`, `closed=True`), `jawline` (`free=True`) + 눈/입/코 가중치 `1.0`, 목 하단(`socket` 경계) 가중치 테이퍼(`0.0~0.25`)로 목 경계 정점 과밀 억제.
   - 관절: 어깨·사타구니(`free=True`), 팔꿈치·손목·무릎·발목(`slice_loop`, `closed=True`) + 관절 부위 `--density` `0.90~0.95`.
   - `curves`가 예각/복잡 토폴로지로 `locked` 실패·타임아웃 시 `free=True`로 재투영한다.
3. **정량 + 시각 게이트**: `openclare measure --json` (`quad_pct == 100%` 또는 `>= 99.5%`, `inverted_faces == 0`, `non_manifold_edges == 0`, `spirals` 최소화)과 2차 와이어프레임 확대 검수를 통과하면 Stage 3(UV/텍스처)로 인계한다.

---

## 3. Blender 뷰포트 수동 후보정 — `stroke_retopo` (선택)

OpenClare + VLM 가이드 이후에도 특정 얼굴 패치나 극점 위치를 사람이 뷰포트에서 직접 다듬거나 수동 심을 그어야 할 때만 사용한다.

[애드온 연결·스트로크 설계와 실행 제약](../../skills/total-3d/modules/stroke-retopo.md)을 확인한다. 변경한 패치의 흐름·심과 보호할 경계를 대조하고 변형 구간을 다시 본다.
