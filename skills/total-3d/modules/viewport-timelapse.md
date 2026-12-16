# Optional — Blender Viewport Making-Of (OBS Timelapse) Choreography

> **적용 범위**: 일반 에셋 제작 시에는 사용하지 않는다. 유저가 유튜브/포트폴리오용 **실시간 블렌더 모델링 메이킹필름(OBS 타임랩스) 녹화**를 명시적으로 요청했을 때만 적용한다.

---

## 1. 뷰포트 연출 4대 원칙

Blender MCP의 `execute_blender_code`는 기본적으로 스크립트 실행이 끝날 때 한 번만 화면을 갱신하므로, 통짜 스크립트로 모델을 만들면 빈 화면에서 갑자기 완성본이 나타난다. 타임랩스 녹화 시에는 다음 4가지를 지킨다:

1. **단계별 점진적 빌드 노출**: 파츠 제작을 눈에 보이는 호흡 단위로 나누어 실행한다: (1) 기본 도형 블록아웃 → (2) 비례 조율 → (3) `Solidify`/`Bevel`/`Boolean` 모디파이어 적용 → (4) 볼트·케이블 등 부가 하드웨어 추가 → (5) 머티리얼 순차 할당 (클레이 → 내부 프레임 → 메인 장갑 → 발광부).
2. **부드러운 카메라 보간 (`smoothstep`)**: 뷰포트 카메라를 순간이동시키지 않는다. `RegionView3D` (`view_location`, `view_rotation`, `view_distance`)를 `smoothstep`으로 보간하면서 매 스텝 `bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=1)`를 호출한다.
3. **Macro / Medium / Micro 앵글 교차**:
   - **Macro**: 전체 실루엣과 글로벌 비례 확인 (3/4 궤도 회전).
   - **Medium**: 다리 어셈블리, 헤드 센서, 몸통 서브 어셈블리 중간 클로즈업.
   - **Micro**: 피스톤 로드, 볼트 서클, 케이블 페룰, 패널 심 클로즈업 점검 후 다시 Macro로 줌아웃.
4. **좌하단 진행도 HUD 오버레이**: 시청자가 현재 작업 단계를 알 수 있도록 좌하단 `POST_PIXEL` HUD (`STAGE XX / YY` + 진행 바)를 표시한다.

---

## 2. 뷰포트 HUD 및 스무스 카메라 스니펫 (`bpy`)

인터랙티브 Blender GUI 세션에서 최초 1회 등록한 뒤, 각 빌드 단계마다 `set_hud(...)`와 `smooth_viewport_move(...)`를 호출한다:

```python
import bpy, blf, gpu, math
from mathutils import Vector, Euler
from gpu_extras.batch import batch_for_shader

HUD_STATE = {
    "stage": "00",
    "total": "21",
    "tag": "ASSET-BUILD",
    "title": "INIT / WORKSPACE",
    "sub": "workspace initialization",
    "progress": 0.0,
}
_hud_handle = None

def _draw_stage_hud():
    font_id = 0
    blf.position(font_id, 40, 95, 0)
    blf.size(font_id, 11)
    blf.color(font_id, 0.7, 0.5, 0.3, 0.9)
    blf.draw(font_id, f"STAGE {HUD_STATE['stage']} / {HUD_STATE['total']}  •  {HUD_STATE['tag']}")
    blf.position(font_id, 40, 68, 0)
    blf.size(font_id, 20)
    blf.color(font_id, 1.0, 0.45, 0.1, 1.0)
    blf.draw(font_id, f"{HUD_STATE['stage']}  {HUD_STATE['title']}")
    blf.position(font_id, 40, 36, 0)
    blf.size(font_id, 12)
    blf.color(font_id, 0.75, 0.75, 0.75, 0.9)
    blf.draw(font_id, HUD_STATE["sub"])
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    w_total = 520
    w_fill = max(2, int(w_total * HUD_STATE["progress"]))
    for width, col in [(w_total, (0.2, 0.2, 0.2, 0.8)), (w_fill, (1.0, 0.45, 0.1, 1.0))]:
        verts = [(40, 54), (40 + width, 54), (40 + width, 57), (40, 57)]
        batch = batch_for_shader(shader, 'TRI_FAN', {"pos": verts})
        shader.bind()
        shader.uniform_float("color", col)
        batch.draw(shader)
    gpu.state.blend_set('NONE')

def set_hud(stage_num: int, title: str, sub: str, total: int = 21, tag: str = "ASSET-BUILD"):
    global _hud_handle
    HUD_STATE.update({
        "stage": f"{stage_num:02d}",
        "total": f"{total:02d}",
        "tag": tag,
        "title": title,
        "sub": sub,
        "progress": max(0.0, min(1.0, stage_num / max(1, total))),
    })
    if _hud_handle is None:
        _hud_handle = bpy.types.SpaceView3D.draw_handler_add(
            _draw_stage_hud, (), 'WINDOW', 'POST_PIXEL'
        )

def clear_hud():
    global _hud_handle
    if _hud_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_hud_handle, 'WINDOW')
        _hud_handle = None

def smooth_viewport_move(target_loc, target_euler_deg, target_dist, steps=40):
    area = next((a for a in bpy.context.screen.areas if a.type == 'VIEW_3D'), None)
    if area is None:
        return
    r3d = area.spaces.active.region_3d
    r3d.view_perspective = 'PERSP'
    start_loc = r3d.view_location.copy()
    start_rot = r3d.view_rotation.copy()
    start_dist = r3d.view_distance
    end_loc = Vector(target_loc)
    end_rot = Euler([math.radians(a) for a in target_euler_deg], 'XYZ').to_quaternion()
    for i in range(1, steps + 1):
        t = i / steps
        s = t * t * (3.0 - 2.0 * t)
        r3d.view_location = start_loc.lerp(end_loc, s)
        r3d.view_rotation = start_rot.slerp(end_rot, s)
        r3d.view_distance = start_dist + (target_dist - start_dist) * s
        bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=1)
```
