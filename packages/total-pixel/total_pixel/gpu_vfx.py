"""Headless GPU GLSL 330 procedural noise & VFX engine powered by ModernGL (MIT)."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Literal

import numpy as np

from total_pixel.frames import Frame, FrameSet, PROJECTION_PRESETS
from total_pixel.style import PixelStyleSpec, STYLE_PRESETS
from total_pixel.vfx import VFXSpec

_VERT_SHADER = """#version 330 core
out vec2 v_uv;
void main() {
    vec2 pos = vec2((gl_VertexID == 1) ? 3.0 : -1.0, (gl_VertexID == 2) ? 3.0 : -1.0);
    v_uv = pos * 0.5 + 0.5;
    gl_Position = vec4(pos, 0.0, 1.0);
}
"""

GLSL_NOISE_LIB = """
float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

vec2 hash22(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.xx + p3.yz) * p3.zy);
}

float hash31(vec3 p3) {
    p3 = fract(p3 * 0.1031);
    p3 += dot(p3, p3.zyx + 31.32);
    return fract((p3.x + p3.y) * p3.z);
}

vec3 mod289(vec3 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec4 mod289(vec4 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec2 mod289(vec2 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec3 permute(vec3 x) { return mod289(((x * 34.0) + 10.0) * x); }
vec4 permute(vec4 x) { return mod289(((x * 34.0) + 10.0) * x); }
vec4 taylorInvSqrt(vec4 r) { return 1.79284291400159 - 0.85373472095314 * r; }

float snoise2(vec2 v) {
    const vec4 C = vec4(0.211324865405187, 0.366025403784439, -0.577350269189626, 0.024390243902439);
    vec2 i = floor(v + dot(v, C.yy));
    vec2 x0 = v - i + dot(i, C.xx);
    vec2 i1 = (x0.x > x0.y) ? vec2(1.0, 0.0) : vec2(0.0, 1.0);
    vec4 x12 = x0.xyxy + C.xxzz;
    x12.xy -= i1;
    i = mod289(i);
    vec3 p = permute(permute(i.y + vec3(0.0, i1.y, 1.0)) + i.x + vec3(0.0, i1.x, 1.0));
    vec3 m = max(0.5 - vec3(dot(x0, x0), dot(x12.xy, x12.xy), dot(x12.zw, x12.zw)), 0.0);
    m = m * m;
    m = m * m;
    vec3 x = 2.0 * fract(p * C.www) - 1.0;
    vec3 h = abs(x) - 0.5;
    vec3 ox = floor(x + 0.5);
    vec3 a0 = x - ox;
    m *= 1.79284291400159 - 0.85373472095314 * (a0 * a0 + h * h);
    vec3 g;
    g.x = a0.x * x0.x + h.x * x0.y;
    g.yz = a0.yz * x12.xz + h.yz * x12.yw;
    return 130.0 * dot(m, g);
}

float snoise3(vec3 v) {
    const vec2 C = vec2(1.0 / 6.0, 1.0 / 3.0);
    const vec4 D = vec4(0.0, 0.5, 1.0, 2.0);
    vec3 i = floor(v + dot(v, C.yyy));
    vec3 x0 = v - i + dot(i, C.xxx);
    vec3 g = step(x0.yzx, x0.xyz);
    vec3 l = 1.0 - g;
    vec3 i1 = min(g.xyz, l.zxy);
    vec3 i2 = max(g.xyz, l.zxy);
    vec3 x1 = x0 - i1 + C.xxx;
    vec3 x2 = x0 - i2 + C.yyy;
    vec3 x3 = x0 - D.yyy;
    i = mod289(i);
    vec4 p = permute(permute(permute(
        i.z + vec4(0.0, i1.z, i2.z, 1.0))
        + i.y + vec4(0.0, i1.y, i2.y, 1.0))
        + i.x + vec4(0.0, i1.x, i2.x, 1.0));
    float n_ = 0.142857142857;
    vec3 ns = n_ * D.wyz - D.xzx;
    vec4 j = p - 49.0 * floor(p * ns.z * ns.z);
    vec4 x_ = floor(j * ns.z);
    vec4 y_ = floor(j - 7.0 * x_);
    vec4 x = x_ * ns.x + ns.yyyy;
    vec4 y = y_ * ns.x + ns.yyyy;
    vec4 h = 1.0 - abs(x) - abs(y);
    vec4 b0 = vec4(x.xy, y.xy);
    vec4 b1 = vec4(x.zw, y.zw);
    vec4 s0 = floor(b0) * 2.0 + 1.0;
    vec4 s1 = floor(b1) * 2.0 + 1.0;
    vec4 sh = -step(h, vec4(0.0));
    vec4 a0 = b0.xzyw + s0.xzyw * sh.xxyy;
    vec4 a1 = b1.xzyw + s1.xzyw * sh.zzww;
    vec3 p0 = vec3(a0.xy, h.x);
    vec3 p1 = vec3(a0.zw, h.y);
    vec3 p2 = vec3(a1.xy, h.z);
    vec3 p3 = vec3(a1.zw, h.w);
    vec4 norm = taylorInvSqrt(vec4(dot(p0, p0), dot(p1, p1), dot(p2, p2), dot(p3, p3)));
    p0 *= norm.x; p1 *= norm.y; p2 *= norm.z; p3 *= norm.w;
    vec4 m = max(0.6 - vec4(dot(x0, x0), dot(x1, x1), dot(x2, x2), dot(x3, x3)), 0.0);
    m = m * m;
    return 42.0 * dot(m * m, vec4(dot(p0, x0), dot(p1, x1), dot(p2, x2), dot(p3, x3)));
}

// Returns vec2(F1 nearest distance, F2 - F1 caustic edge distance)
vec2 voronoi2(vec2 x) {
    vec2 n = floor(x);
    vec2 f = fract(x);
    float d1 = 8.0;
    float d2 = 8.0;
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            vec2 g = vec2(float(i), float(j));
            vec2 o = hash22(n + g);
            vec2 r = g + o - f;
            float d = length(r);
            if (d < d1) { d2 = d1; d1 = d; }
            else if (d < d2) { d2 = d; }
        }
    }
    return vec2(d1, d2 - d1);
}

float fbm_simplex(vec3 p, int octaves) {
    float sum = 0.0;
    float amp = 0.52;
    float freq = 1.0;
    for (int i = 0; i < 6; i++) {
        if (i >= octaves) break;
        sum += amp * (snoise3(p * freq) * 0.5 + 0.5);
        freq *= 2.04;
        amp *= 0.5;
    }
    return sum;
}

float ridged_fbm(vec3 p, int octaves) {
    float sum = 0.0;
    float amp = 0.55;
    float freq = 1.0;
    for (int i = 0; i < 6; i++) {
        if (i >= octaves) break;
        float n = 1.0 - abs(snoise3(p * freq));
        sum += amp * n * n;
        freq *= 2.1;
        amp *= 0.48;
    }
    return clamp(sum, 0.0, 1.0);
}

vec2 curl_noise(vec2 p, float z) {
    float e = 0.05;
    float n1 = snoise3(vec3(p.x, p.y + e, z));
    float n2 = snoise3(vec3(p.x, p.y - e, z));
    float n3 = snoise3(vec3(p.x + e, p.y, z));
    float n4 = snoise3(vec3(p.x - e, p.y, z));
    return vec2((n1 - n2) / (2.0 * e), -(n3 - n4) / (2.0 * e));
}

vec2 domain_warp(vec2 p, float z, float strength) {
    vec2 q = vec2(fbm_simplex(vec3(p, z), 3), fbm_simplex(vec3(p + vec2(5.2, 1.3), z + 1.7), 3));
    vec2 r = vec2(fbm_simplex(vec3(p + 2.2 * q + vec2(1.7, 9.2), z + 0.5), 3),
                  fbm_simplex(vec3(p + 2.2 * q + vec2(8.3, 2.8), z + 2.3), 3));
    return p + (r - 0.5) * 2.0 * strength;
}

vec3 ramp3(float v, vec3 c0, vec3 c1, vec3 c2) {
    v = clamp(v, 0.0, 1.0);
    return (v < 0.5) ? mix(c0, c1, v * 2.0) : mix(c1, c2, (v - 0.5) * 2.0);
}

vec3 ramp4(float v, vec3 c0, vec3 c1, vec3 c2, vec3 c3) {
    v = clamp(v, 0.0, 1.0);
    if (v < 0.333) return mix(c0, c1, v / 0.333);
    if (v < 0.666) return mix(c1, c2, (v - 0.333) / 0.333);
    return mix(c2, c3, (v - 0.666) / 0.334);
}
"""

_FRAG_WRAPPER = """#version 330 core
uniform vec2 u_res;
uniform vec2 u_pivot;
uniform float u_t;
uniform int u_frame;
uniform int u_frames;
uniform float u_seed;
{extra_uniforms}

layout(location = 0) out vec4 out_base;
layout(location = 1) out vec4 out_aux;

{noise_lib}

float ease_out_cubic(float t) {{
    float u = 1.0 - clamp(t, 0.0, 1.0);
    return 1.0 - u * u * u;
}}

float star_flare(vec2 d, float radius, float points, float sharpness) {{
    float r = length(d);
    float a = atan(d.y, d.x);
    float sr = radius * (0.12 + 0.88 * pow(abs(cos(a * points * 0.5)), sharpness));
    return clamp(1.0 - r / max(0.5, sr), 0.0, 1.0);
}}

{fragment_body}

void main() {{
    // Image coordinates with (0,0) at top-left matching FrameSet / PIL / NumPy.
    vec2 px = vec2(gl_FragCoord.x, u_res.y - gl_FragCoord.y);
    vec2 d = px - u_pivot;
    vec4 base_col = vec4(0.0);
    float h_val = 0.0;
    float e_val = 0.0;
    float pid_val = 0.0;
    render_vfx(px, d, base_col, h_val, e_val, pid_val);
    out_base = clamp(base_col, 0.0, 1.0);
    out_aux = vec4(clamp(h_val, 0.0, 1.0), clamp(e_val, 0.0, 1.0), clamp(pid_val / 255.0, 0.0, 1.0), 1.0);
}}
"""


def _uniform_decls(uniforms: dict[str, Any] | None) -> str:
    if not uniforms:
        return ""
    lines = []
    for k, v in uniforms.items():
        if isinstance(v, int):
            lines.append(f"uniform int {k};")
        elif isinstance(v, float):
            lines.append(f"uniform float {k};")
        elif isinstance(v, (tuple, list)):
            n = len(v)
            lines.append(f"uniform vec{n} {k};")
    return "\n".join(lines)


def render_glsl_vfx_frameset(
    spec: VFXSpec,
    fragment_body: str,
    uniforms: dict[str, Any] | None = None,
    tags: dict[str, tuple[int, int]] | None = None,
) -> FrameSet:
    """Render a deterministic multi-channel VFX FrameSet via headless ModernGL GLSL 330 MRT."""
    import moderngl

    ctx = moderngl.create_standalone_context(require=330)
    try:
        frag_src = _FRAG_WRAPPER.format(
            extra_uniforms=_uniform_decls(uniforms),
            noise_lib=GLSL_NOISE_LIB,
            fragment_body=fragment_body,
        )
        prog = ctx.program(vertex_shader=_VERT_SHADER, fragment_shader=frag_src)
        vao = ctx.vertex_array(prog, [])

        tex_base = ctx.texture((spec.width, spec.height), 4)
        tex_aux = ctx.texture((spec.width, spec.height), 4)
        fbo = ctx.framebuffer(color_attachments=[tex_base, tex_aux])
        fbo.use()

        pv = spec.resolved_pivot()
        for uname, uval in (
            ("u_res", (float(spec.width), float(spec.height))),
            ("u_pivot", (float(pv[0]), float(pv[1]))),
            ("u_frames", int(spec.frames)),
            ("u_seed", float(spec.seed)),
        ):
            if uname in prog:
                prog[uname].value = uval
        if uniforms:
            for k, v in uniforms.items():
                if k in prog:
                    prog[k].value = v

        frames: list[Frame] = []
        for fi in range(spec.frames):
            t = fi / max(1, spec.frames - 1) if spec.frames > 1 else 0.5
            if "u_frame" in prog:
                prog["u_frame"].value = int(fi)
            if "u_t" in prog:
                prog["u_t"].value = float(t)
            fbo.clear(0.0, 0.0, 0.0, 0.0)
            vao.render(moderngl.TRIANGLES, vertices=3)

            raw_base = np.frombuffer(fbo.read(components=4, attachment=0), dtype=np.uint8).reshape((spec.height, spec.width, 4))
            raw_aux = np.frombuffer(fbo.read(components=4, attachment=1), dtype=np.uint8).reshape((spec.height, spec.width, 4))
            # Flip vertically so OpenGL bottom-origin matches PIL/NumPy top-origin.
            base = np.ascontiguousarray(raw_base[::-1])
            aux = np.ascontiguousarray(raw_aux[::-1])
            height_arr = aux[:, :, 0].copy()
            emit_arr = aux[:, :, 1].copy()
            pid_arr = aux[:, :, 2].copy()
            opaque = base[:, :, 3] > 8
            height_arr[~opaque] = 0
            emit_arr[~opaque] = 0
            pid_arr[~opaque] = 0

            frames.append(
                Frame(
                    base=base,
                    height=height_arr,
                    part_id=pid_arr,
                    emit=emit_arr,
                    ms=spec.ms,
                    pivot=pv,
                    meta={"backend": "moderngl_glsl330", "is_hit_frame": fi in spec.hit_frames},
                )
            )
        fbo.release()
        tex_base.release()
        tex_aux.release()
        vao.release()
        prog.release()
    finally:
        ctx.release()

    return FrameSet(
        frames=frames,
        width=spec.width,
        height=spec.height,
        pivot=spec.resolved_pivot(),
        tags=dict(tags) if tags else {"vfx": (0, spec.frames - 1)},
        projection=spec.projection,
    )


def render_glsl_seamless_noise(
    tile_size: int,
    mode: Literal["voronoi_stone", "water_caustics", "fbm_moss"] = "voronoi_stone",
    seed: int = 0,
    cells: int = 6,
) -> tuple[np.ndarray, np.ndarray]:
    """Generate a mathematically seamless periodic GPU noise tile returning (intensity_float32, height_uint8)."""
    import moderngl

    frag = """#version 330 core
uniform vec2 u_res;
uniform float u_seed;
uniform int u_mode;
uniform float u_cells;
out vec4 out_col;

vec2 hash22p(vec2 p, float period) {
    p = mod(mod(p, period) + period, period);
    vec3 p3 = fract(vec3(p.xyx + u_seed * 0.17) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.xx + p3.yz) * p3.zy);
}

vec2 voronoi_periodic(vec2 uv, float period) {
    vec2 x = uv * period;
    vec2 n = floor(x);
    vec2 f = fract(x);
    float d1 = 8.0;
    float d2 = 8.0;
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            vec2 g = vec2(float(i), float(j));
            vec2 o = hash22p(n + g, period);
            vec2 r = g + o - f;
            float d = length(r);
            if (d < d1) { d2 = d1; d1 = d; }
            else if (d < d2) { d2 = d; }
        }
    }
    return vec2(d1, d2 - d1);
}

float pnoise(vec2 uv, float period) {
    vec2 x = uv * period;
    vec2 i = floor(x);
    vec2 f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    float a = hash22p(i, period).x;
    float b = hash22p(i + vec2(1.0, 0.0), period).x;
    float c = hash22p(i + vec2(0.0, 1.0), period).x;
    float d = hash22p(i + vec2(1.0, 1.0), period).x;
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

void main() {
    vec2 uv = (gl_FragCoord.xy - 0.5) / u_res;
    float v = 0.0;
    if (u_mode == 0) {
        vec2 vr = voronoi_periodic(uv, u_cells);
        v = clamp(0.22 + 0.78 * smoothstep(0.02, 0.28, vr.y) * (0.72 + 0.28 * (1.0 - vr.x)), 0.0, 1.0);
    } else if (u_mode == 1) {
        vec2 vr1 = voronoi_periodic(uv, u_cells);
        vec2 vr2 = voronoi_periodic(uv + vec2(0.37, 0.61), u_cells);
        float c = pow(clamp(1.0 - min(vr1.y, vr2.y) * 2.2, 0.0, 1.0), 1.4);
        v = clamp(0.25 + 0.72 * c, 0.0, 1.0);
    } else {
        v = 0.55 * pnoise(uv, u_cells) + 0.30 * pnoise(uv, u_cells * 2.0) + 0.15 * pnoise(uv, u_cells * 4.0);
    }
    out_col = vec4(v, v, v, 1.0);
}
"""
    mode_map = {"voronoi_stone": 0, "water_caustics": 1, "fbm_moss": 2}
    ctx = moderngl.create_standalone_context(require=330)
    try:
        prog = ctx.program(vertex_shader=_VERT_SHADER, fragment_shader=frag)
        vao = ctx.vertex_array(prog, [])
        tex = ctx.texture((tile_size, tile_size), 4)
        fbo = ctx.framebuffer(color_attachments=[tex])
        fbo.use()
        prog["u_res"].value = (float(tile_size), float(tile_size))
        prog["u_seed"].value = float(seed)
        prog["u_mode"].value = mode_map[mode]
        prog["u_cells"].value = float(cells)
        vao.render(moderngl.TRIANGLES, vertices=3)
        arr = np.frombuffer(fbo.read(components=4), dtype=np.uint8).reshape((tile_size, tile_size, 4))[::-1, :, 0].copy()
        fbo.release()
        tex.release()
        vao.release()
        prog.release()
    finally:
        ctx.release()
    return (arr.astype(np.float32) / 255.0), arr


@dataclass(frozen=True)
class GPUVFXPreset:
    id: str
    label: str
    spec: VFXSpec
    style: PixelStyleSpec
    fragment_body: str
    beats: tuple[int, int, int, int]
    normal_strength: float = 2.2


GPU_VFX_PRESETS: dict[str, GPUVFXPreset] = {
    "crosscode_plasma_slash": GPUVFXPreset(
        id="crosscode_plasma_slash",
        label="CrossCode GPU\nPlasma Slash (64x64)",
        spec=VFXSpec(64, 64, 8, ms=60, pivot=(32, 34), seed=101, projection=PROJECTION_PRESETS["topdown_4way"], hit_frames=(2,), peak_frame=2),
        style=STYLE_PRESETS["crosscode_16bit"],
        beats=(1, 2, 4, 6),
        normal_strength=2.2,
        fragment_body="""
void render_vfx(vec2 px, vec2 d, out vec4 base_col, out float h_val, out float e_val, out float pid_val) {
    float u = u_t;
    vec2 sd = vec2(d.x, d.y / 0.72);
    float r = length(sd);
    float ang = degrees(atan(sd.y, sd.x));
    float start_deg = -155.0;
    float span = 215.0;
    float arc_u = mod(ang - start_deg + 360.0, 360.0) / span;
    float head = ease_out_cubic(min(1.0, u * 1.55));
    float tail = smoothstep(0.18, 0.96, u);
    float fade = 1.0 - smoothstep(0.55, 1.0, u);

    vec2 wp = domain_warp(sd * 0.11, u * 2.2 + u_seed * 0.1, 0.55);
    vec2 vr = voronoi2(wp * 1.7 + vec2(u * 2.5, -u * 1.8));
    float crack = pow(clamp(1.0 - vr.y * 3.8, 0.0, 1.0), 1.8);

    float in_arc = step(tail, arc_u) * step(arc_u, head);
    float pos = clamp((arc_u - tail) / max(0.05, head - tail), 0.0, 1.0);
    float thick = (11.5 * pow(sin(pos * 3.14159), 0.6) * (0.4 + 0.6 * pos)) * (0.4 + 0.6 * fade);
    float warp_r = 21.0 + (snoise3(vec3(sd * 0.14, u * 3.0)) * 2.4);
    float dist = abs(r - warp_r);
    float blade = in_arc * clamp(1.0 - dist / max(0.8, thick), 0.0, 1.0);
    float energy = clamp(blade * (0.55 + 0.55 * pos + 0.55 * crack), 0.0, 1.0);

    // Impact plasma glint at peak
    float flash = (u_frame == 2) ? star_flare(d - vec2(4.0, -2.0), 19.0, 4.0, 14.0) : 0.0;
    // Trailing Voronoi spark shards
    float spark_zone = smoothstep(0.15, 0.85, u) * (1.0 - smoothstep(0.75, 1.0, u));
    float sp = step(0.82, hash21(floor(px * 0.5) + floor(u * 6.0))) * step(abs(r - (20.0 + u * 10.0)), 6.0) * spark_zone * in_arc;

    float cov = max(max(blade, flash), sp * 0.9);
    if (cov > 0.08) {
        vec3 col = ramp4(max(energy, flash), vec3(0.12, 0.30, 0.42), vec3(0.28, 0.82, 0.84), vec3(0.95, 0.94, 0.82), vec3(1.0, 0.95, 0.68));
        if (sp > blade && sp > flash) col = vec3(1.0, 0.92, 0.62);
        base_col = vec4(col, 1.0);
        h_val = clamp(max(blade * 0.88 + crack * 0.2, flash), 0.0, 1.0);
        e_val = clamp(max(energy * 0.95, flash), 0.0, 1.0);
        pid_val = (flash > blade) ? 20.0 : 10.0;
    }
}
""",
    ),
    "maplestory_galaxy_nova": GPUVFXPreset(
        id="maplestory_galaxy_nova",
        label="MapleStory GPU\nGalaxy Nova (96x96)",
        spec=VFXSpec(96, 96, 10, ms=60, pivot=(48, 68), seed=202, projection=PROJECTION_PRESETS["side_scroll"], hit_frames=(4, 5), peak_frame=4),
        style=STYLE_PRESETS["maplestory_sd"],
        beats=(1, 4, 6, 8),
        normal_strength=2.0,
        fragment_body="""
void render_vfx(vec2 px, vec2 d, out vec4 base_col, out float h_val, out float e_val, out float pid_val) {
    float u = u_t;
    // Perspective ground magic seal
    vec2 gd = vec2(d.x, d.y / 0.38);
    float gr = length(gd);
    float ga = atan(gd.y, gd.x) + u * 2.6;
    float seal_r = 34.0 * (0.45 + 0.55 * ease_out_cubic(min(1.0, u / 0.32)));
    float seal_env = smoothstep(0.0, 0.16, u) * (1.0 - smoothstep(0.75, 1.0, u));
    float ring1 = clamp(1.0 - abs(gr - seal_r) / 1.9, 0.0, 1.0);
    float ring2 = clamp(1.0 - abs(gr - seal_r * 0.68) / 1.5, 0.0, 1.0);
    float sector = 3.14159265 / 3.0;
    float loc = abs(mod(ga, sector) - sector * 0.5);
    float hex_r = (seal_r * 0.84 * cos(sector * 0.5)) / max(0.3, cos(loc));
    float hex = clamp(1.0 - abs(gr - hex_r) / 1.5, 0.0, 1.0);
    float seal = max(max(ring1, ring2), hex) * seal_env;

    // Swirling curl-noise nebula pillar
    float p_u = clamp((u - 0.24) / 0.72, 0.0, 1.0);
    float p_env = smoothstep(0.0, 0.2, p_u) * (1.0 - smoothstep(0.58, 1.0, p_u));
    vec2 flow = curl_noise(d * 0.045, u * 1.6 + u_seed * 0.05);
    vec2 pd = d + flow * 4.2;
    float ny = clamp(-d.y / 58.0, 0.0, 1.2);
    float half_w = mix(17.0, 29.0, sin(clamp(ny, 0.0, 1.0) * 3.14159)) * (0.45 + 0.55 * p_env);
    float mask_p = step(-6.0, -d.y) * step(-d.y, 62.0) * clamp(1.0 - abs(pd.x) / max(1.0, half_w), 0.0, 1.0);
    float neb = fbm_simplex(vec3(pd * 0.065 - vec2(0.0, u * 2.8), u * 1.4 + u_seed * 0.03), 4);
    vec2 vr = voronoi2(pd * 0.12 - vec2(0.0, u * 4.0));
    float stars = pow(clamp(1.0 - vr.x * 2.4, 0.0, 1.0), 4.0);
    float pillar = clamp((mask_p * (0.78 + 0.65 * neb) - 0.10) * 1.55 * p_env, 0.0, 1.0);

    float flash = (u_frame == 4) ? star_flare(d - vec2(0.0, -24.0), 32.0, 4.0, 14.0) : 0.0;
    float cov = max(max(seal, pillar), flash);
    if (cov > 0.12) {
        vec3 col_seal = ramp3(seal * 1.2, vec3(0.30, 0.54, 0.90), vec3(0.43, 0.94, 1.0), vec3(1.0, 0.98, 0.95));
        vec3 col_pil = ramp4(clamp(pillar * 0.8 + stars * 0.65, 0.0, 1.0),
                             vec3(0.30, 0.36, 0.86), vec3(0.94, 0.42, 0.61), vec3(1.0, 0.83, 0.36), vec3(1.0, 0.98, 0.95));
        vec3 col = (pillar >= seal) ? col_pil : col_seal;
        if (flash > max(pillar, seal)) col = vec3(1.0, 0.98, 0.95);
        base_col = vec4(col, 1.0);
        h_val = clamp(max(pillar * 0.92, seal * 0.45), 0.0, 1.0);
        e_val = clamp(max(max(pillar * 0.9, seal * 0.85), max(stars * pillar, flash)), 0.0, 1.0);
        pid_val = (pillar >= seal) ? 14.0 : 12.0;
    }
}
""",
    ),
    "dnf_inferno_cleave": GPUVFXPreset(
        id="dnf_inferno_cleave",
        label="DNF GPU\nInferno Cleave (128x96)",
        spec=VFXSpec(128, 96, 8, ms=50, pivot=(64, 54), seed=303, projection=PROJECTION_PRESETS["side_scroll"], hit_frames=(2, 3), peak_frame=2),
        style=STYLE_PRESETS["dnf_action"],
        beats=(1, 2, 4, 6),
        normal_strength=2.4,
        fragment_body="""
void render_vfx(vec2 px, vec2 d, out vec4 base_col, out float h_val, out float e_val, out float pid_val) {
    float u = u_t;
    vec2 sd = vec2(d.x + 2.0, (d.y + 4.0) / 0.66);
    vec2 wsd = domain_warp(sd * 0.05, u * 2.0 + u_seed * 0.1, 0.32) / 0.05;
    float r = length(wsd);
    float ang = degrees(atan(sd.y, sd.x));
    float arc_u = mod(ang + 170.0 + 360.0, 360.0) / 215.0;
    float head = ease_out_cubic(min(1.0, u * 1.65));
    float tail = smoothstep(0.14, 0.92, u);
    float fade = 1.0 - smoothstep(0.55, 1.0, u);
    float in_arc = step(tail, arc_u) * step(arc_u, head);
    float pos = clamp((arc_u - tail) / max(0.06, head - tail), 0.0, 1.0);
    float thick = 21.0 * pow(sin(pos * 3.14159), 0.55) * (0.45 + 0.55 * pos) * (0.35 + 0.65 * fade);
    float dist = abs(r - 45.0);
    float fire_n = ridged_fbm(vec3(sd * 0.09, u * 3.2), 4);
    float slash = in_arc * clamp(1.0 - dist / max(0.8, thick * (0.7 + 0.55 * fire_n)), 0.0, 1.0);

    // Molten cracked ground shockwave
    float su = clamp((u - 0.14) / 0.86, 0.0, 1.0);
    vec2 gd = vec2(d.x - 4.0, (d.y - 24.0) / 0.30);
    float gr = length(gd);
    float ga = atan(gd.y, gd.x);
    float spikes = 1.0 + 0.38 * pow(max(0.0, cos(ga * 10.0)), 3.0);
    float sr = mix(10.0, 56.0, ease_out_cubic(su)) * spikes;
    float sthick = mix(12.0, 2.2, su);
    float shock = step(0.14, u) * clamp(1.0 - abs(gr - sr) / max(0.8, sthick), 0.0, 1.0) * (1.0 - smoothstep(0.55, 1.0, su));
    float magma_crack = step(gr, sr) * smoothstep(0.66, 0.92, ridged_fbm(vec3(gd * 0.12, 0.3), 3)) * (1.0 - su) * step(0.14, u);

    float flash = (u_frame == 2) ? star_flare(d - vec2(18.0, 2.0), 38.0, 4.0, 14.0) : 0.0;
    float cov = max(max(slash, max(shock, magma_crack)), flash);
    if (cov > 0.10) {
        float heat = clamp(max(slash * (0.5 + 0.65 * pos + 0.25 * fire_n), max(shock * 0.85, magma_crack * 0.7)), 0.0, 1.0);
        vec3 col = ramp4(max(heat, flash), vec3(0.32, 0.08, 0.14), vec3(0.85, 0.23, 0.19), vec3(1.0, 0.62, 0.18), vec3(1.0, 0.98, 0.88));
        if (magma_crack > max(slash, shock) && flash < 0.2) col = ramp3(magma_crack, vec3(0.45, 0.12, 0.20), vec3(1.0, 0.45, 0.16), vec3(1.0, 0.92, 0.55));
        base_col = vec4(col, 1.0);
        h_val = clamp(max(slash * 0.95, shock * 0.65), 0.0, 1.0);
        e_val = clamp(max(heat * 0.95, flash), 0.0, 1.0);
        pid_val = (slash >= shock) ? 10.0 : 11.0;
    }
}
""",
    ),
    "octopath_caustic_flame": GPUVFXPreset(
        id="octopath_caustic_flame",
        label="Octopath GPU\nCaustic Flame (64x80)",
        spec=VFXSpec(64, 80, 10, ms=70, pivot=(32, 66), seed=404, projection=PROJECTION_PRESETS["hd2d_ortho"], hit_frames=(3, 4), peak_frame=4),
        style=STYLE_PRESETS["octopath_hd2d"],
        beats=(1, 4, 6, 8),
        normal_strength=3.0,
        fragment_body="""
void render_vfx(vec2 px, vec2 d, out vec4 base_col, out float h_val, out float e_val, out float pid_val) {
    float u = u_t;
    float env = smoothstep(0.0, 0.20, u) * (1.0 - smoothstep(0.62, 1.0, u));
    vec2 curl = curl_noise(d * 0.06 - vec2(0.0, u * 1.2), u * 1.4 + u_seed * 0.05);
    vec2 pd = d + curl * 3.2;
    float ny = clamp(-d.y / 58.0, -0.05, 1.05);
    float width_env = mix(20.0, 6.5, smoothstep(0.0, 1.0, ny));
    float env_y = step(-4.0, -d.y) * step(-d.y, 58.0) * (1.0 - smoothstep(0.76, 1.02, ny));
    float cyl = clamp(1.0 - abs(pd.x) / max(1.0, width_env), 0.0, 1.0);
    float n_fbm = fbm_simplex(vec3(pd * 0.08 - vec2(0.0, u * 3.6), u * 1.5), 4);
    vec2 vr = voronoi2(pd * 0.11 - vec2(0.0, u * 4.0));
    float caustic = pow(clamp(1.0 - vr.y * 2.4, 0.0, 1.0), 1.6);

    float density = clamp((cyl * env_y * (0.82 + 0.55 * n_fbm + 0.25 * caustic) - 0.10) * 1.75 * env, 0.0, 1.0);
    // Ground amber ring
    vec2 gd = vec2(d.x, d.y / 0.34);
    float ring = clamp(1.0 - abs(length(gd) - mix(6.0, 24.0, ease_out_cubic(u))) / 2.6, 0.0, 1.0) * env;

    float cov = max(density, ring * 0.85);
    if (cov > 0.10) {
        // Soot at top / outer shell receives dynamic HD-2D light (emit=0); inner fire core glows
        float heat = clamp(density * (1.08 - 0.72 * ny) + caustic * 0.28 * (1.0 - ny), 0.0, 1.0);
        vec3 col = ramp4(max(heat, ring * 0.75), vec3(0.18, 0.13, 0.14), vec3(0.55, 0.22, 0.18), vec3(1.0, 0.65, 0.28), vec3(0.98, 0.91, 0.73));
        base_col = vec4(col, 1.0);
        // Strong curved cylindrical dome height for dramatic 360-deg normal lighting
        h_val = clamp(max(sqrt(clamp(cyl, 0.0, 1.0)) * (0.65 + 0.35 * n_fbm) * env_y, ring * 0.4), 0.0, 1.0);
        e_val = clamp(smoothstep(0.32, 0.95, max(heat, ring * 0.8)), 0.0, 1.0);
        pid_val = (density >= ring) ? 14.0 : 11.0;
    }
}
""",
    ),
    "celeste_aurora_dash": GPUVFXPreset(
        id="celeste_aurora_dash",
        label="Celeste GPU\nAurora Dash (48x48)",
        spec=VFXSpec(48, 48, 8, ms=55, pivot=(24, 24), seed=505, projection=PROJECTION_PRESETS["side_scroll"], hit_frames=(1,), peak_frame=1),
        style=STYLE_PRESETS["celeste_crisp"],
        beats=(0, 1, 3, 5),
        normal_strength=1.5,
        fragment_body="""
void render_vfx(vec2 px, vec2 d, out vec4 base_col, out float h_val, out float e_val, out float pid_val) {
    float u = u_t;
    float r = length(d);
    float ang = atan(d.y, d.x);
    float facet = snoise2(vec2(cos(ang), sin(ang)) * 3.0 + u_seed) * 1.4;
    float cur_r = mix(5.0, 21.0, ease_out_cubic(u));
    float thick = mix(6.5, 1.6, u);
    float ring = clamp(1.0 - abs(r - (cur_r + facet * 0.6)) / max(0.7, thick), 0.0, 1.0);
    float flash = (u_frame == 1) ? star_flare(d, 19.0, 4.0, 16.0) : 0.0;
    float shards = step(0.84, cos(ang * 6.0 + u * 2.0)) * step(abs(r - (cur_r + 1.5)), 3.2) * (1.0 - u);

    float cov = max(max(ring, flash), shards);
    if (cov > 0.14) {
        vec3 col = ramp3(max(ring * 0.75, max(flash, shards)), vec3(0.44, 0.36, 0.62), vec3(0.25, 0.65, 0.72), vec3(0.38, 1.0, 0.88));
        if (flash > 0.65) col = vec3(1.0, 0.95, 0.71);
        base_col = vec4(col, 1.0);
        h_val = clamp(cov, 0.0, 1.0);
        e_val = clamp(cov, 0.0, 1.0);
        pid_val = 11.0;
    }
}
""",
    ),
    "metalslug_billow_blast": GPUVFXPreset(
        id="metalslug_billow_blast",
        label="Metal Slug GPU\nBillow Blast (80x80)",
        spec=VFXSpec(80, 80, 10, ms=65, pivot=(40, 62), seed=606, projection=PROJECTION_PRESETS["side_scroll"], hit_frames=(2,), peak_frame=3),
        style=STYLE_PRESETS["metal_slug_shaded"],
        beats=(1, 2, 4, 8),
        normal_strength=2.6,
        fragment_body="""
void render_vfx(vec2 px, vec2 d, out vec4 base_col, out float h_val, out float e_val, out float pid_val) {
    float u = u_t;
    float env = smoothstep(0.0, 0.14, u) * (1.0 - smoothstep(0.68, 1.0, u));
    float rise = u * 16.0;
    // Iconic multi-lobe mushroom fireball puffs via Worley cellular domes
    float puff_field = 0.0;
    float puff_h = 0.0;
    vec2 centers[5];
    centers[0] = vec2(0.0, -8.0 - rise * 0.4);
    centers[1] = vec2(-13.0 * (0.4 + 0.6 * u), -14.0 - rise * 0.7);
    centers[2] = vec2(13.0 * (0.4 + 0.6 * u), -13.0 - rise * 0.65);
    centers[3] = vec2(-6.0, -24.0 - rise * 0.9);
    centers[4] = vec2(7.0, -22.0 - rise * 0.85);
    float radii[5] = float[5](17.0, 13.0, 13.0, 12.0, 12.0);
    for (int i = 0; i < 5; i++) {
        float pr = radii[i] * (0.45 + 0.75 * ease_out_cubic(min(1.0, u * 1.4)));
        vec2 dp = d - centers[i];
        float dist = length(dp) / max(1.0, pr);
        float dome = sqrt(max(0.0, 1.0 - dist * dist));
        puff_field = max(puff_field, dome);
    }
    vec2 vr = voronoi2(d * 0.12 - vec2(0.0, u * 2.5));
    float cell_bump = clamp(1.0 - vr.x * 1.25, 0.0, 1.0);
    float warp_n = fbm_simplex(vec3(d * 0.09 - vec2(0.0, u * 2.8), u * 1.5), 3);
    float body = clamp((puff_field * (0.65 + 0.35 * cell_bump + 0.25 * warp_n) - 0.15) * 1.5 * env, 0.0, 1.0);

    // Expanding chunky ground dust shockwave
    vec2 gd = vec2(d.x, (d.y - 4.0) / 0.28);
    float gr = length(gd);
    float sr = mix(8.0, 36.0, ease_out_cubic(u));
    float dust = clamp(1.0 - abs(gr - sr) / max(1.0, mix(8.0, 2.0, u)), 0.0, 1.0) * (1.0 - smoothstep(0.5, 1.0, u));
    float flash = (u_frame == 2) ? star_flare(d - vec2(0.0, -10.0), 28.0, 8.0, 12.0) : 0.0;

    float cov = max(max(body, dust), flash);
    if (cov > 0.12) {
        // Cooling from white-gold -> orange -> soot gray over lifetime u
        float core_temp = clamp(puff_field * (1.25 - 0.85 * u) + warp_n * 0.25 - 0.15, 0.0, 1.0);
        vec3 col = ramp4(max(core_temp, flash), vec3(0.22, 0.21, 0.18), vec3(0.78, 0.38, 0.17), vec3(1.0, 0.78, 0.28), vec3(1.0, 0.97, 0.82));
        if (dust > body && dust > flash) col = ramp3(dust, vec3(0.42, 0.45, 0.48), vec3(0.85, 0.71, 0.29), vec3(1.0, 0.97, 0.82));
        base_col = vec4(col, 1.0);
        h_val = clamp(max(puff_field * (0.75 + 0.25 * cell_bump), dust * 0.4), 0.0, 1.0);
        e_val = clamp(smoothstep(0.38, 0.92, max(core_temp, flash)), 0.0, 1.0);
        pid_val = (body >= dust) ? 14.0 : 11.0;
    }
}
""",
    ),
}
