# Retopology Recipes (`TA-Modeler`)

감면 후보는 [정적 메시 진단](../../../packages/total-retopo/README.md#static-mesh-audit)으로 오브젝트별 삼각형·면적 0·비인접 교차 후보를 비교할 수 있다. 열린 가장자리 수나 예산만으로 판정하지 않는다.

Stage 1 하이폴리(`.glb`/`.obj`/`.blend`/`.fbx`)를 게임용 쿼드 로우·미드폴리로 변환할 때의 **`total-retopo`(OpenClare `GPL-3.0` 프로세스 격리 CLI + Blender 헤드리스)** 라우팅과, VLM 가이드 정제·수동 `stroke_retopo` 후보정 지침이다.

- `total-retopo` 패키지와 CLI 사용: `packages/total-retopo/` (`retopo_asset`, `total-retopo run`)
- `stroke_retopo`를 쓰지 않는 파츠는 Stage 3([baking-pbr.md](baking-pbr.md)) 전 `xatlas` UV 언랩·패킹을 기본으로 사용한다(AI 고밀도 메시에 Blender `smart_project` 금지).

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

### A. 설치
소스는 비공개 저장소 [3Hoo/3ho-blender-extensions](https://github.com/3Hoo/3ho-blender-extensions)의 `stroke_retopo/`에 있다(로컬 클론 `<BLENDER_EXTENSIONS_DIR>`).
```powershell
$repo = "<BLENDER_EXTENSIONS_DIR>"   # 없으면 git clone https://github.com/3Hoo/3ho-blender-extensions $repo
blender --command extension build --source-dir "$repo/stroke_retopo" --output-dir $env:TEMP
blender --command extension install-file -r user_default -e "$env:TEMP/stroke_retopo-0.1.0.zip"
```
Blender 4.2 이상. 설치 후 N 패널 `Retopo` 탭이 생긴다. 코드를 고치면 다시 빌드·설치하고 Blender를 재시작한다. 테스트 실행법은 저장소 README에 있다.

### B. 에이전트 절차 (Rust Blender MCP `exec` 또는 Blender Python)

애드온이 활성화된 대상 창과 씬을 확인한다. `exec` 정책이 모듈 호출을 막으면 권한을 바꾸지 않는다. 수동 작업을 선택한 경우에만 같은 창의 Scripting → Text Editor에서 실행한다.

```python
from bl_ext.user_default.stroke_retopo import api
api.setup("HighPoly", edge_length=0.05)            # 대상 메시, 목표 쿼드 크기(월드 단위)
api.snapshot("FRONT", "./tmp/front.png")          # 정사각 이미지. 읽어서 형상을 본다
api.snapshot("FRONT", "./tmp/face.png", focus=(x, y, z), width=0.24)  # 확대: focus 중심, 한 변 width(월드). 아래 view 호출에 같은 focus·width를 준다
api.add_stroke([(0.30, 0.42), (0.70, 0.42)], view="FRONT")        # 그 이미지의 0~1 좌표(좌상단 원점)
api.add_stroke([(x, y, z), ...], closed=True)      # 또는 월드 좌표. 가장 가까운 표면에 붙는다
api.add_stroke([(0.05, 0.4), (0.95, 0.4)], view="FRONT", through=True)  # 관통: 팔·다리를 가로지르는 한 줄 → 둘레 링
api.add_point_line([(x, y, z), ...], closed=True, toward=(0, 1, 0))  # 점을 표면 따라 이음. 점마다 노드, 50° 넘게 꺾이면 코너
api.add_point_line([(u, v), ...], view="FRONT", focus=(x, y, z), width=0.24)  # 같은 일을 스냅샷 이미지 좌표로
api.image_point((x, y, z), "FRONT", focus=(x, y, z), width=0.24)  # 월드 점 → 그 스냅샷의 (u, v): state() 노드를 이미지에서 찾을 때
api.move_vertex(node_id, (x, y, z))                # state()["nodes"]의 노드 이동. 지나는 스트로크는 양옆 다음 노드까지만 따라옴
api.set_mirror("X")                                # 대상의 로컬 X 평면 기준 대칭. "XY"처럼 여러 축 가능, None이면 끔
api.set_empty((x, y, z))                           # 그 점이 든 패치를 비워 둠(status "empty"). empty=False 다시 채움, None 토글
api.join_at((x, y, z))                             # 그 점에서 끝과 끝으로 만난 두 스트로크를 하나로(한 스트로크의 양 끝이면 루프)
api.set_uv_seam(edge=id)                           # 그 변에서 UV를 자름(near=(x, y, z)도 됨). seam=False 뗌, None 토글
api.unwrap()                                       # rebuild 후 심을 따라 UVMap으로 펼치고 같은 텍셀 밀도로 0~1에 배치
state = api.state()                                # 패치별 status / reason 확인
report = api.rebuild()                             # <target>_retopo 메시 생성·교체
```
0. **시작 전 정렬을 확인한다.** 정면이 -Y, 위가 +Z이고 좌우 대칭면이 로컬 X=0인지 본다. 돌아가 있으면 리토폴로지용 사본을 회전·이동해 맞추고 Transform을 적용한 뒤 `setup`한다(결과는 같은 변환의 역으로 원본 위치에 되돌린다). 대칭이면 `set_mirror("X")`로 한쪽만 긋는다. 정렬해야 `FRONT` 스냅샷이 실제 정면이 되어 뷰 스트로크가 고르게 붙는다.
1. **보기 → 긋기 → 확인을 뷰마다 반복한다.** `snapshot(view)`의 픽셀 좌표를 크기로 나눈 값이 곧 `add_stroke(view=...)` 좌표다. 뷰는 `FRONT/BACK/LEFT/RIGHT/TOP/BOTTOM` 또는 `(yaw, pitch)` 각도. `snapshot`은 3D 뷰포트로 렌더하므로 GUI Blender(MCP)에서만 된다(`blender -b`에서는 `no opengl context` 오류). 프레임은 대상 전체를 담으므로, 흉상처럼 대상의 일부만 작업할 때는 이미지 안에서 그 부위가 작다.
2. **뷰 스트로크는 그은 선을 따라 표면에 붙는다.** 그 뷰에서 가려지거나 시선과 거의 평행한(약 75° 이상) 면(턱 아래, 코 밑, 돌출부 뒤)을 지나가면 그은 선을 화면 안쪽으로 자른 단면을 따라 이어진다. 그래서 스냅샷에 보이지 않는 면에도 스트로크가 생길 수 있다. 실루엣 밖으로 나가거나 떨어진 다른 부위(분리된 셸 등)로 넘어가면 끊긴다(`missed_points`는 스트로크가 되지 못한 샘플 수, 여러 `added_splines`). 선의 시작·끝이 실루엣 근처면 그 부분은 버려지므로, 실루엣 근처는 그 면이 정면으로 보이는 다른 뷰에서 긋는다.
3. **둘러싸는 루프는 관통(`through=True`)으로 긋는다.** 부위를 완전히 가로지르는 선(양 끝이 실루엣 밖)은 앞면과 뒷면을 이어 닫힌 링 하나가 된다. 원통형 부위는 가로선 몇 개와 정면·측면 세로선 하나씩이면 캡까지 채워진다. 부위 안에서 시작하거나 끝나는 선은 뒷면 스트로크가 따로 추가된다. 이미 그어진 열린 스트로크는 `api.wrap_around(index, 방향)`으로 링으로 바꾼다.
4. **좌우 대칭이면 `set_mirror`를 켜고 한쪽만 긋는다.** 대칭면 위의 중심선, 좌우로 대칭인 스트로크, 반대편에 이미 그어진 스트로크와 겹치는 반사본은 중복되지 않는다. 미러 설정은 대상을 바꿔도 유지되므로 `setup()` 결과의 `mirror`를 확인한다. 가로 스트로크는 중심선을 조금 지나치게 그으면 대칭면에서 잘려 반사본과 만난다(대상이 완전 대칭이 아니어도 된다). 대칭면 위에 긋는 선은 이미지의 대칭면 위치에 둔다: 확대 스냅샷이면 `focus`의 x를 대칭면(로컬 0)에 둔다. 비대칭 대상의 전체 프레임 중심(u=0.5)은 대칭면이 아니다. 대칭면에서 `snap` 거리 안을 따라가는 구간은 대칭면 위의 스트로크가 되고, 살짝 넘어간 부분은 대칭면에 붙는다. `state()`의 `edges[].stroke`는 스플라인 번호이고, 반사본은 `kind`가 `copy`다.
5. **`state()`의 `patches[].reason`을 읽고 고친다.** 빈 영역은 이유가 적혀 나온다: 코너 수가 2~6을 벗어남, 떨어진 루프가 여럿 들어 있는 루프, 원판 영역을 이루지 않는 닫힌 루프(팔을 감는 링만 있는 경우, `issues`), 핀으로 고정된 변 때문에 합이 홀수이거나 띠의 두 둘레가 어긋남, 모델을 감아 돌거나 주름에서 접힌 영역(`runs round the model or folds over a crease`: 이마를 한 바퀴 두른 띠, 코 밑 주름에 걸친 칸 → 선을 더 그어 나눈다). **`failed`가 0이어도 결과 메시의 경계 루프 수를 확인한다**: 의도한 경계(목 아래 등) 밖에 경계가 있으면 이유가 붙은 패치를 찾는다. 코너가 0~1개인 루프(눈 둘레 루프 하나 등)는 둘레 4등분에 코너가 자동으로 들어가 채워진다.
6. **한 변으로 쓸 긴 선은 이어 긋는다.** 열린 끝(아무것도 닿지 않은 끝)에서 시작하거나 거기서 끝나는 `add_stroke`는 그 스트로크를 이어 한 스플라인이 된다(결과의 `joined`, 끄려면 `join=False`). 양 끝을 이으면 루프가 된다. 따로 만든 두 스트로크가 끝과 끝으로 만나면 그 자리에 노드가 생겨 변과 분할 수가 둘로 나뉜다(`add_point_line`의 구간이 이렇다) → `join_at(그 점)`으로 합친다.
7. `open_ends`는 다른 스트로크에 닿지 못한 끝이다. `add_stroke`의 열린 끝은 Edge Length 절반 안의 노드·스트로크·대칭면에 붙는다(`snap_ends`로 거리 조절, 0이면 끔; 결과의 `snapped`가 붙은 대상). 그보다 멀면 스트로크를 더 길게 긋는다. 교차점을 지나친 짧은 꼬리(Edge Length의 절반 미만)는 여기에 나오지 않는다.
8. **정확한 코너·경계는 `add_point_line`으로 둔다.** 점 사이마다 스트로크 하나가 생겨 모든 점이 노드가 된다(`add_stroke`의 꺾임 판정에 기대지 않아도 된다). 점 사이는 `toward` 방향(뷰 방향, 예: FRONT는 `(0, 1, 0)`)에서 직선으로 보이는 표면 경로이고, 그 경로가 이어지지 않으면 표면 법선 평면으로 잇는다. 둘 다 안 되면 몇 번째 점인지 적힌 `ValueError`가 나므로 그 사이에 점을 더 둔다. 노드 위치를 고칠 때는 지우고 다시 긋지 말고 `move_vertex`로 옮긴다. 다른 노드는 그대로이고, 대칭면 위 노드는 대칭면에 남는다.
9. 밀도는 `set_edge_length(길이)`로 전체를, `set_subdivisions(개수, edge=id)`로 한 변을 바꾼다. 마주 보는 변의 개수를 다르게 주면 그 패치 안에 특이점(3·5-valence)이 생긴다.
10. **UV는 스트로크로 자른다.** UV 아일랜드 경계로 쓸 변마다 `set_uv_seam(edge=id)`(미러면 반대쪽도 따라온다)를 주고 `unwrap()`한다. 심과 열린 경계로 둘러싸인 영역이 아일랜드 하나이고, `rebuild()`/`unwrap()` 결과의 `mesh.uv_islands`·`mesh.uv_seams`로 확인한다. `rebuild()`는 결과 메시를 새로 만들어 UV를 지우므로(심 표시는 남는다) 스트로크를 고친 뒤에는 `unwrap()`을 다시 한다.
11. `rebuild()`(또는 `unwrap()`) 뒤 `snapshot`으로 와이어를 확인하고, 사람에게 넘긴다.

### C. 스트로크 설계 원칙
- **루프 먼저.** 관절(팔꿈치·무릎·손목)마다 둘러싸는 닫힌 스트로크 3개, 눈·입 주변 동심 루프, 목·허리 둘레. 그다음 루프를 가로지르는 세로 스트로크로 코너를 만든다.
- **눈·입의 동심 루프는 닫힌 스트로크를 겹쳐 긋기만 하면 된다.** 루프 안의 루프 사이는 띠로 채워지고, 띠의 안쪽·바깥쪽 둘레는 같은 분할 수가 되어 동심 에지 루프가 된다. 두 루프를 잇는 스트로크가 없으면 이음선(`kind`가 `seam`, `stroke` -1) 하나가 자동으로 들어간다. 방사 방향 에지의 위치를 정하려면 두 루프 사이에 스트로크를 긋는다. 한 루프 안에 서로 떨어진 루프가 둘 이상이면(얼굴 윤곽 안의 두 눈) 자동으로 채우지 않으므로 스트로크로 나눈다.
- **코너는 교차, 끝남, 꺾임에서 생긴다.** 두 스트로크가 교차(X)하는 곳, 한 스트로크가 다른 스트로크에서 끝나는(T) 곳, 스트로크가 짧은 구간(`snap`의 4배)에서 표면 위로 약 50° 넘게 꺾이는 곳이 코너다(표면이 휘어 같이 꺾이는 곳, 예를 들어 콧날을 넘는 곳은 코너가 아니다). T는 끝나는 쪽 패치에만 코너이고, 건너편 패치에는 변 위의 점이다. `add_stroke`는 기본(`smooth=True`)으로 점들을 매끈한 곡선으로 잇기 때문에 꺾임이 잘 생기지 않는다. 꺾인 코너가 필요하면 `smooth=False`로 꼭짓점을 그대로 넘기고, 필요 없으면 점을 완만하게 준다.
- `snap`은 스트로크의 끝에만 적용된다(끝이 그 거리 안에 들어온 스트로크에 붙는다). 끝이 아닌 곳에서 가까이 지나가기만 하는 두 스트로크는 만나지 않으며, 실제로 교차하거나 맞닿은 곳(`snap`의 1/4 이내)에서만 노드가 생긴다. 좁은 간격으로 나란한 스트로크(귀 테두리의 양쪽)는 그대로 두 선이다.
- 끝과 끝이 매끈하게 이어진 두 스트로크는 한 선으로 읽힌다(이은 자리는 코너가 아니다). 다만 이은 자리에 노드가 생겨 변이 나뉘므로, 한 변이어야 하면 이어 긋거나 `join_at`으로 합친다. 열린 스트로크의 끝이 자기 시작 부분으로 돌아와 `snap` 안에 닿거나 겹치면 닫힌 루프로 읽힌다.
- **부위 일부만 덮을 때는 경계를 닫힌 루프로 긋고 반대편을 비운다.** 머리만 리토폴로지하며 턱선을 닫힌 루프로 그으면 그 반대편(목·가슴)도 한 패치로 채워진다 → 반대편 표면의 한 점으로 `api.set_empty((x, y, z))`. 비운 패치는 `status`가 `empty`이고 `save_strokes`/`load_strokes`(되돌리기)에 함께 담긴다.
- **주름 위에 선을 놓는다. 패치가 주름을 가로지르게 두지 않는다.** 표정·관절에서 접히는 곳이 곧 에지 루프 자리이고, 주름을 가로지르는 패치는 내부 정점이 뭉치거나 뒤집히며 접힘 실패(`runs round the model or folds over a crease`)가 난다.
  - 얼굴: 팔자 주름(콧방울 옆→입가 바깥)은 입 바깥 루프의 일부로 긋는다. 코 밑에 가로선을 따로 긋지 않는다. 눈꺼풀 주름, 아랫입술 아래 주름(턱 주름), 턱선에도 각각 선이 지나간다.
  - 관절: 접히는 안쪽 주름(팔꿈치 안쪽, 무릎 뒤)을 링이 지나가게 한다.
- **극점(3·5갈래 정점)은 접히지 않는 평평한 곳**(볼 가운데, 이마, 정수리)에 오도록 패치를 나눈다.
- **패치는 4각을 기본으로**, 흐름이 갈라지는 곳(어깨, 사타구니, 볼)에만 3각·5각 패치를 둔다. 특이점은 덜 변형되는 평평한 곳에 오게 한다.
- **끝점(pole)에서 스트로크를 교차시킨다.** 구·캡은 둘레 루프 하나만으로는 코너가 없어 채워지지 않는다. 꼭대기를 지나는 스트로크 두 개가 교차하면 3각 패치 4개가 된다.
- 스트로크는 서로 조금 지나치게 긋는다. 남는 꼬리는 무시된다.
- **UV 영역을 생각하며 긋는다.** 심이 될 선은 눈에 덜 띄는 곳(뒤통수·목 뒤, 팔·다리 안쪽, 옷·파츠 경계)에 스트로크로 둔다. 원통형 부위는 길이 방향 선 하나를 심으로 자르면 펴지고, 닫힌 표면(구·머리)은 심 없이는 펴지지 않는다. 한 아일랜드가 반구보다 많이 휘면 늘어남이 커지므로 심을 더 넣어 나눈다.

### D. 사람 후보정
사람용 사용법(Draw 툴 단축키, 패널 항목, 다듬기, 주의)은 확장 저장소 [README](https://github.com/3Hoo/3ho-blender-extensions#stroke_retopo-사용법)에 있다. 넘길 때 알려 줄 것:
- N 패널 `Retopo` → **Draw Strokes**로 이어 그리면 마우스를 뗄 때마다 쿼드가 다시 계산된다(수백 쿼드 기준 0.1~0.25초). 뷰포트 아래 툴바에서 Draw·Point·Edit·Erase·Count·UV Seam 모드(`1`~`6`)를 고르고, `T` 관통, `Ctrl+Z` 취소. Draw로 열린 끝에서 이어 그으면 한 선이 된다. Erase 모드에서 선이 없는 영역 안을 클릭하면 그 영역을 비우고(다시 클릭하면 채운다), 두 선이 끝과 끝으로 만난 흰 점을 클릭하면 한 선으로 합친다. UV Seam 모드에서 변을 클릭해 자르고 패널의 **Unwrap UVs**로 펼친다. 채워지지 않은 영역에는 주황 테두리와 이유가 뜬다.
- **Rebuild는 결과 메시를 통째로 교체한다.** `<target>_retopo`의 정점을 직접 다듬기 시작했다면 다시 Rebuild하지 않는다(다른 이름으로 복제해 두고 작업).
- 스컬프트 등으로 대상 형상을 바꿨으면 `api.clear_cache()` 후 Rebuild한다.

### E. 현재 한계
- 패치 내부 정점은 균등 라플라시안 스무딩 후 표면 투영이다. 심하게 오목한 패치나 얇은 파츠를 감싸는 패치에서는 면이 뒤집히거나 반대편 표면에 붙을 수 있다 → 패치를 나눈다.
- 미러는 스트로크를 반사할 뿐 메시를 반쪽만 만들어 복제하지 않는다. 대상이 비대칭이거나 홀짝 보정이 한쪽 변에만 걸리면 결과가 완전한 대칭이 아닐 수 있다 → 완전 대칭이 필요하면 반쪽만 남기고 Mirror 모디파이어를 쓴다.
- 관통은 시선 방향으로 가장 뒤쪽 면을 잡는다. 사이에 다른 부위가 끼어 있으면(몸통 앞의 팔) 링이 되지 않는다.
- 분할 수는 변의 길이로 정해진다. 네모난 패치도 마주 보는 변의 길이가 다르면 수가 달라져 안에 특이점이 생긴다 → `set_subdivisions`로 마주 보는 변을 맞춘다(동심 루프 사이의 띠만 자동으로 맞춰진다).
- 서로 겹쳐 나란히 달리는 두 스트로크(기존 선 위에 덧그린 선)는 한 곳에서만 만난 것으로 처리된다. 덧그린 선이 기존 선을 여러 번 넘나들면 그 주변 영역이 이유 표시 없이 비어 있을 수 있다 → 덧그리지 말고 기존 스트로크를 고치거나 지우고 다시 긋는다. 대칭면을 따라가는 선은 이 문제가 없다(대칭면에 붙는다).
- 미구현: 척추(spine) 스케치, 자동완성 제안, 코너 추가/삭제 UI, 패치 안 특이점 이동.
- 한 씬에 세션 하나(대상 하나)만 유지한다. Edge Length·Mirror는 씬 단위 값이라 대상을 바꿔도 그대로다 → 크기가 다른 대상으로 옮기면 `setup(대상, edge_length=...)`로 다시 준다.
- Draw 툴의 재계산은 마우스를 뗄 때 한 번이다(긋는 도중에는 선만 보인다). 그리는 중간의 덜 닫힌 영역은 실패 패치로 세어지고 비어 있다.

### F. 출처와 고지
- 방법: Takayama et al., *Sketch-Based Generation and Editing of Quad Meshes* (SIGGRAPH 2013). 패치 채우기: Takayama et al., *Pattern-Based Quadrangulation for N-Sided Patches* (SGP 2014). 패턴 표는 논문 그림과 저자 공개 데모 소스(라이선스 표기 없음)를 참고해 옮겼고 나머지는 독자 구현이다.
- 스케치 기반 방법에는 미국 특허 US 9,349,216 B2(Disney Enterprises / ETH Zurich)가 등록되어 있다. 배포하거나 미국에서 사용하기 전에 확인한다.
