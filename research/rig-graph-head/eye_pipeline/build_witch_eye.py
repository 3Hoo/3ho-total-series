"""Blender headless: compile new image-conditioned lid rings into an existing authored skin port."""

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Vector

DONOR = "c29399f59ae0e7f1194976f16fee5842a0993f30a30cb85b98ed088ee2459438"


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def px(v):
    v = np.asarray(v)
    return np.stack([290 + 2000 * v[..., 0], 290 - 2000 * (v[..., 2] - 1.264)], axis=-1)


def point(x, y, depth):
    return np.array([(x - 290) / 2000, depth, 1.264 + (290 - y) / 2000])


def ema(x, w=1):
    x = np.asarray(x)
    return np.convolve(
        np.pad(x, w, mode="edge"), np.ones(2 * w + 1) / (2 * w + 1), mode="valid"
    )


def labels(edges, n, split_uv):
    parent = list(range(n))

    def root(k):
        while k != parent[k]:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for members in edges.values():
        for a, auv in members:
            for b, buv in members:
                if not split_uv or auv == buv:
                    parent[root(b)] = root(a)
    lookup = {}
    result = []
    for i in range(n):
        k = root(i)
        result.append(lookup.setdefault(k, len(lookup)))
    return np.array(result)


class Part:
    def __init__(self, name):
        self.name = name
        self.v = []
        self.faces = []
        self.uv = []
        self.mat = []
        self.moves = defaultdict(dict)
        self.groups = defaultdict(list)

    def vert(self, p, group=None):
        i = len(self.v)
        self.v.append(np.array(p, dtype=float))
        if group:
            self.groups[group].append(i)
        return i

    def face(self, ids, uv, mat=0):
        self.faces.append(tuple(map(int, ids)))
        self.uv.append(uv)
        self.mat.append(mat)

    def deform(self, i, key, target):
        self.moves[key][i] = np.array(target) - self.v[i]

    def object(self, mats):
        me = bpy.data.meshes.new(self.name)
        me.from_pydata(self.v, [], self.faces)
        me.update()
        assert not me.validate(verbose=False)
        ob = bpy.data.objects.new(self.name, me)
        bpy.context.scene.collection.objects.link(ob)
        for m in mats:
            me.materials.append(m)
        uv = me.uv_layers.new(name="UVMap")
        uv.data.foreach_set(
            "uv", np.asarray([p for f in self.uv for p in f], np.float32).ravel()
        )
        me.polygons.foreach_set("material_index", np.asarray(self.mat, np.int32))
        me.polygons.foreach_set("use_smooth", np.ones(len(self.faces), bool))
        for k, ids in self.groups.items():
            ob.vertex_groups.new(name=k).add(ids, 1, "REPLACE")
        if self.moves:
            ob.shape_key_add(name="Basis")
            base = np.asarray(self.v)
            for name, changes in self.moves.items():
                k = ob.shape_key_add(name=name, from_mix=False)
                data = base.copy()
                ids = list(changes)
                data[ids] += list(changes.values())
                k.data.foreach_set("co", data.astype("f").ravel())
                k.slider_min = -1 if name in {"Gaze.X", "Gaze.Z"} else 0
        return ob


def tone(name, rgb):
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*rgb, 1)
    m.use_nodes = True
    nt = m.node_tree
    bs = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    bs.inputs["Base Color"].default_value = (*rgb, 1)
    bs.inputs["Roughness"].default_value = 0.87
    bs.inputs["Specular IOR Level"].default_value = 0.1
    bs.inputs["Emission Color"].default_value = (*rgb, 1)
    bs.inputs["Emission Strength"].default_value = 0.26
    return m


def strip(part, a, b, uvs, mat):
    for j in range(len(a) - 1):
        ids = [a[j], b[j], b[j + 1], a[j + 1]]
        part.face(ids, [uvs[i] for i in ids], mat)


def main():
    par = argparse.ArgumentParser()
    par.add_argument("--obs", required=True, type=Path)
    par.add_argument("--depth", required=True, type=Path)
    par.add_argument("--iris-dir", required=True, type=Path)
    par.add_argument("--out", required=True, type=Path)
    a = par.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    a.out.mkdir(parents=True, exist_ok=False)
    donor = Path(bpy.data.filepath)
    assert sha(donor) == DONOR, "adapter requires the pinned production donor"
    data = json.loads(a.obs.read_text("utf8"))
    assert (
        data["status"] == "observed"
        and sha(Path(data["image"]["path"])) == data["image"]["sha256"]
    )
    dr = json.loads((a.depth.parent / "evidence.json").read_text())
    assert dr["source_sha256"] == data["image"]["sha256"]
    depth = np.load(a.depth)
    eye = data["eyes"]
    centers = np.array(
        [eye[s]["iris"]["centroid_xy_px"] for s in ("image_left", "image_right")]
    )
    gap = np.linalg.norm(np.diff(centers, axis=0))
    dx, dy = (centers[1] - centers[0]) / gap
    rot = np.array([[dx, dy], [-dy, dx]])
    scale = 168 / gap

    def project(arr):
        return (np.asarray(arr) - centers.mean(0)) @ rot.T * scale + [290, 307]

    scene = bpy.context.scene
    scene.frame_set(1)
    ob = bpy.data.objects["Body"]
    me = ob.data
    mats = list(me.materials)
    world = np.array(ob.matrix_world)
    v = np.array([p.co[:] for p in me.vertices]) @ world[:3, :3].T + world[:3, 3]
    faces = [list(f.vertices) for f in me.polygons]
    uv = np.array([u.uv[:] for u in me.uv_layers.active.data])
    fuv = [uv[list(f.loop_indices)] for f in me.polygons]
    edges = defaultdict(list)
    for i, ff in enumerate(faces):
        for j, u in enumerate(ff):
            k = (j + 1) % len(ff)
            edges[tuple(sorted([u, ff[k]]))].append(
                (
                    i,
                    tuple(
                        sorted([tuple(fuv[i][j].round(5)), tuple(fuv[i][k].round(5))])
                    ),
                )
            )
    islands = labels(edges, len(faces), False)
    charts = labels(edges, len(faces), True)
    assert len(v) == 4077 and len(faces) == 3497
    shell = Part("Witch • skin and new eyelids")
    inputs = {}
    cut = set()
    srcuv = {}
    for f in np.flatnonzero(charts == 4):
        srcuv.update(zip(faces[f], fuv[f]))
    for side, chart in [("image_left", 5), ("image_right", 2)]:
        core = set(map(int, np.flatnonzero(charts == chart)))
        assert len(core) == 48
        area = set(core)
        rings = []
        for step in range(3):
            bd = {
                e
                for e, fs in edges.items()
                if len(fs) == 2 and sum(i in area for i, _ in fs) == 1
            }
            g = defaultdict(list)
            for x, y in bd:
                g[x].append(y)
                g[y].append(x)
            assert len(g) == 16 and all(len(n) == 2 for n in g.values())
            loop = [min(g, key=lambda i: v[i, 0])]
            while len(loop) < len(g):
                loop.append(next(i for i in g[loop[-1]] if i not in loop))
            if px(v[loop[:8]])[:, 1].mean() > px(v[loop[8:]])[:, 1].mean():
                loop = [loop[0]] + loop[:0:-1]
            assert np.argmax(v[loop, 0]) == 8
            rings.append(loop)
            if step < 2:
                area.update(i for e in bd for i, _ in edges[e])
        cut.update(area)
        inputs[side] = (core, rings)
    kept = [
        i
        for i in range(len(faces))
        if islands[i] in (0, 1, 2, 41, 42, 43, 29, 30) and i not in cut
    ]
    used = sorted({k for i in kept for k in faces[i]})
    remap = {k: shell.vert(v[k]) for k in used}
    for i in kept:
        shell.face([remap[k] for k in faces[i]], fuv[i], me.polygons[i].material_index)
    lashmat = tone("Witch • blue black liner", (0.014, 0.012, 0.027))
    browmat = tone("Witch • espresso brow", (0.032, 0.020, 0.033))
    rim_mat = tone("Witch • wet lid edge", (0.52, 0.32, 0.34))
    mats.extend([lashmat, browmat, rim_mat])
    lash_id, brow_id, wet_id = range(len(mats) - 3, len(mats))
    parts = [shell]
    report = {}
    contact_checks = {}
    source_normal = depth["depth"]
    cro = depth["crop_xyxy"]
    span = dr["runs"]["face"]["eye_sample_span_model_units"]

    def src_depth_xy(q):
        p = (np.asarray(q) - [290, 307]) @ rot / scale + centers.mean(0) - cro[:2]
        x, y = np.clip(p, [1, 1], np.array(source_normal.shape[::-1]) - [3, 3])
        i, j = int(x), int(y)
        a, b = x - i, y - j
        return float(
            (1 - b) * ((1 - a) * source_normal[j, i] + a * source_normal[j, i + 1])
            + b * ((1 - a) * source_normal[j + 1, i] + a * source_normal[j + 1, i + 1])
        )

    for side, chart, iris_comp, left in [
        ("image_left", 5, 7, True),
        ("image_right", 2, 5, False),
    ]:
        mark = eye[side]
        code = "R" if left else "L"
        key = "Blink." + code
        core, rings = inputs[side]
        outer = rings[-1]
        out_v = v[outer]
        out_xy = px(out_v)
        rim0 = v[rings[0]]
        p0 = px(rim0)
        eye_center = project(mark["iris"]["centroid_xy_px"])
        xc, yc = eye_center

        def obs(k):
            return project(mark[k][0]["points_xy_px"])

        up, lo = obs("upper_lid"), obs("lower_lid")
        up = up[np.argsort(up[:, 0])]
        lo = lo[np.argsort(lo[:, 0])]
        up[:, 1] = ema(up[:, 1], 2)
        lo[:, 1] = ema(lo[:, 1], 2)
        width = up[-1, 0] - up[0, 0]
        xl = max(out_xy[0, 0] + 4, min(up[0, 0], lo[0, 0]) - 0.09 * width)
        xr = min(out_xy[8, 0] - 4, max(up[-1, 0], lo[-1, 0]) + 0.09 * width)
        w = xr - xl
        assert w > 50
        yl = 0.58 * up[0, 1] + 0.42 * lo[0, 1]
        yr = 0.58 * up[-1, 1] + 0.42 * lo[-1, 1]

        def design(t):
            return (
                np.stack([(1 - t) ** 2, 2 * t * (1 - t), t * t], axis=-1)
                * (t * (1 - t))[..., None]
            )

        coeff = []
        for cv, sign in [(lo, 1), (up, -1)]:
            t = np.clip((cv[:, 0] - xl) / w, 0, 1)
            M = design(t)
            a0 = np.linalg.solve(
                M.T @ M + np.eye(3) * 0.012, M.T @ (cv[:, 1] - yl * (1 - t) - yr * t)
            )
            coeff.append(sign * np.clip(sign * a0, 0.012 * w, 1.15 * w))

        def arc(t, upper):
            t = np.asarray(t)
            return np.array(
                [xl + w * t, yl * (1 - t) + yr * t + design(t) @ coeff[int(upper)]]
            )

        def closing(t):
            u = arc(t, True)
            l = arc(t, False)
            return 0.24 * u + 0.76 * l - [0, 1.2 * np.sin(t * np.pi)]

        depthfit = np.polyfit((p0[:, 0] - xc) / w, rim0[:, 1], 2)
        d0 = src_depth_xy(eye_center)
        tri = out_xy - eye_center
        mat = np.stack((tri, np.roll(tri, -1, axis=0)), axis=2)
        invtri = np.linalg.inv(mat)
        center_depth = float(np.polyval(depthfit, 0) - 0.003)

        def ocular(q):
            ab = invtri @ (q - eye_center)
            j = int(np.argmax(ab.min(axis=1)))
            r = ab[j].sum()
            a0, b0 = ab[j]
            y0 = center_depth * (1 - r) + a0 * out_v[j, 1] + b0 * out_v[(j + 1) % 16, 1]
            local = src_depth_xy(q)
            learned = (
                np.clip((local - d0) / span, -0.10, 0.10) * 0.008
                if math.isfinite(local)
                else 0.0
            )
            return float(
                y0
                - 0.0016 * max(0.0, 1 - r * r)
                + learned * max(0.0, 1 - r * r)
                + max(0.0, r - 0.93) ** 2 * 0.065
            )

        # Interpolate the production UV chart in the replacement region, retaining the exact authored UVs at its perimeter.
        uvo = np.array([srcuv[i] for i in outer])
        uvfit = np.linalg.lstsq(np.c_[out_xy, np.ones(16)], uvo, rcond=None)[0]
        coord = lambda p: np.r_[p, 1] @ uvfit
        n = 16
        Ts = np.r_[np.linspace(0, 1, n + 1), np.linspace(1, 0, n + 1)[1:-1]]
        upp = np.arange(2 * n) <= n
        targets = np.array([arc(t, b) for t, b in zip(Ts, upp)])
        closes = np.array([closing(t) for t in Ts])
        high = np.array(
            [(out_v[j // 2] + out_v[((j + 1) // 2) % 16]) / 2 for j in range(32)]
        )
        Uhigh = np.array(
            [(uvo[j // 2] + uvo[((j + 1) // 2) % 16]) / 2 for j in range(32)]
        )
        d_uv = {remap[idx]: uv for idx, uv in zip(outer, uvo)}

        def sample(j, r, b, margin=0):
            outerpt = high[j]
            st = px(outerpt)
            inner = targets[j] * (1 - b) + closes[j] * b
            q = (1 - r) * st + r * inner
            blend = r * r * (3 - 2 * r)
            z = (
                ocular(q)
                + (1 - blend) * (outerpt[1] - ocular(st))
                + blend * (-0.0017 + margin)
            )
            z -= 0.00055 * np.sin(r * np.pi) ** 2
            return point(*q, z)

        last = None
        allrows = []
        for ri, r in enumerate([0.22, 0.45, 0.67, 0.85, 1.0, 1.0]):
            row = []
            for j in range(32):
                back = 0.0016 if ri == 5 else 0.0
                base = sample(j, r, 0, back)
                mid = sample(j, r, 0.5, back)
                end = sample(j, r, 1, back)
                i = shell.vert(base, "Lid." + code)
                shell.deform(i, key, end)
                shell.deform(i, "Arc." + code, base + mid - (base + end) / 2)
                row.append(i)
                d_uv[i] = (1 - r) * Uhigh[j] + r * coord(targets[j])
            if last is None:
                for j in range(16):
                    a0 = remap[outer[j]]
                    b0 = remap[outer[(j + 1) % 16]]
                    a1, b1, c1 = row[2 * j], row[2 * j + 1], row[(2 * j + 2) % 32]
                    for poly in ([a0, a1, b1], [a0, b1, c1, b0]):
                        shell.face(poly, [d_uv[k] for k in poly])
            else:
                strip(
                    shell,
                    last + [last[0]],
                    row + [row[0]],
                    d_uv,
                    wet_id if ri == 5 else 0,
                )
            allrows.append(row)
            last = row
        contact_checks[code] = [allrows[4], key]
        report[code] = {
            "outer_existing_vertices": 16,
            "rim_vertices": 32,
            "new_skin_rings": 6,
            "reference_crop": mark["crop"]["bbox_xyxy_px"],
            "observed_rim_length_px": [len(up), len(lo)],
            "ocular_depth_prior": "authored socket depth + bounded relative MoGe detail",
        }
        # Use the native curved optical islands independently of the new skin and lash topology.
        iris_mat = tone("Witch • sampled iris " + code, (0.08, 0.27, 0.38))
        nt = iris_mat.node_tree
        bs = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(str(a.iris_dir / (side + ".png")))
        tex.image.pack()
        nt.links.new(tex.outputs["Color"], bs.inputs["Base Color"])
        nt.links.new(tex.outputs["Color"], bs.inputs["Emission Color"])
        bs.inputs["Emission Strength"].default_value = 0.0
        bs.inputs["Specular IOR Level"].default_value = 0.08
        emission = nt.nodes.new("ShaderNodeEmission")
        nt.links.new(tex.outputs["Color"], emission.inputs[0])
        emission.inputs[1].default_value = 0.93
        mix = nt.nodes.new("ShaderNodeMixShader")
        mix.inputs[0].default_value = 0.83
        nt.links.new(bs.outputs[0], mix.inputs[1])
        nt.links.new(emission.outputs[0], mix.inputs[2])
        nt.links.new(
            mix.outputs[0],
            next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs["Surface"],
        )
        iris_id = len(mats)
        mats.append(iris_mat)
        for name, ii in [
            ("Sclera", sorted(core)),
            ("Iris", list(np.flatnonzero(islands == iris_comp))),
        ]:
            part = Part(name + "." + code)
            parts.append(part)
            sv = sorted({k for i in ii for k in faces[i]})
            pp = px(v[sv])
            mn = pp.min(0)
            mx = pp.max(0)
            tmp = {}
            iris_w = (
                (
                    mark["iris"]["support_bbox_xyxy_px"][2]
                    - mark["iris"]["support_bbox_xyxy_px"][0]
                )
                * scale
                * 1.08
            )
            artist_uv = {k: u for fi in ii for k, u in zip(faces[fi], fuv[fi])}
            us = np.array(list(artist_uv.values()))
            uvmin = us.min(0)
            uvsize = np.maximum(us.max(0) - uvmin, 1e-6)
            for j, k in enumerate(sv):
                if name == "Sclera":
                    norm = (pp[j] - (mn + mx) / 2) / (mx - mn)
                    q = np.array([(xl + xr) / 2, yc]) + norm * [
                        w * 1.19,
                        max(1.0, lo[:, 1].max() - up[:, 1].min()) * 2.1,
                    ]
                    ab = invtri @ (q - eye_center)
                    ri = max(0, float(ab[np.argmax(ab.min(axis=1))].sum()))
                    cutoff = 0.74 + 0.22 * (1 - math.exp(-max(0, ri - 0.74) / 0.22))
                    q = eye_center + (q - eye_center) * min(1, cutoff / max(ri, 1e-8))
                    depthval = (
                        ocular(q)
                        + 0.0038
                        + 0.011 * np.clip((ri - 0.69) / 0.35, 0, 1) ** 2
                    )
                else:
                    norm = ((artist_uv[k] - uvmin) / uvsize - 0.5) * [1, -1]
                    norm[0] *= (
                        1
                        if np.corrcoef(pp[:, 0], [artist_uv[k0][0] for k0 in sv])[0, 1]
                        > 0
                        else -1
                    )
                    q = eye_center + norm * [iris_w, iris_w * 0.99] - [0, 2.4]
                    depthval = ocular(q) + 0.0019
                new = part.vert(point(*q, depthval))
                tmp[k] = new
                if name != "Sclera":
                    travel = np.array([w * 0.125, -w * 0.06])
                    for axis, mask in [("X", [1, 0]), ("Z", [0, 1])]:
                        part.deform(
                            new, "Gaze." + axis, point(*(q + travel * mask), depthval)
                        )
                    for gx in (-1, 0, 1):
                        for gz in (-1, 0, 1):
                            if gx or gz:
                                dest = q + travel * [gx, gz]
                                part.deform(
                                    new,
                                    f"Surface.{gx}.{gz}",
                                    point(*q, ocular(dest) + depthval - ocular(q)),
                                )
            for fi in ii:
                coords = (
                    [
                        (px(part.v[tmp[k]]) - eye_center + [0, 2.4])
                        / [iris_w, iris_w * 0.99]
                        * [1, -1]
                        + 0.5
                        for k in faces[fi]
                    ]
                    if name == "Iris"
                    else fuv[fi]
                )
                part.face(
                    [tmp[k] for k in faces[fi]],
                    coords,
                    iris_id if name == "Iris" else 0,
                )
        lash = Part("Upper lash." + code)
        parts.append(lash)
        la = {}
        striprows = []
        for j in range(29):
            u = j / 28
            temporal = u if not left else 1 - u
            basecurve = arc(u, True)
            sample_curve = (
                project(mark["lash"]["segments"][0]["points_xy_px"])
                if mark["lash"]["segments"]
                else up
            )
            sample_curve = sample_curve[np.argsort(sample_curve[:, 0])]
            thick = np.clip(
                basecurve[1]
                - np.interp(basecurve[0], sample_curve[:, 0], sample_curve[:, 1]),
                2,
                7,
            )
            thick *= 0.03 + 0.97 * np.sin(np.pi * u) ** 0.62
            wing = (temporal**10) * 4.8
            row = []
            for h in [0.0, 0.52, 1.0]:

                def lashpt(b):
                    q = (1 - b) * basecurve + b * closing(u)
                    q = q + np.array(
                        [(1 if not left else -1) * wing, -thick * h - wing * 0.68]
                    )
                    return point(*q, ocular(q) - 0.0026 - 0.00045 * np.sin(np.pi * h))

                pt = lashpt(0)
                i = lash.vert(pt)
                end = lashpt(1)
                lash.deform(i, key, end)
                lash.deform(i, "Arc." + code, pt + lashpt(0.5) - (pt + end) / 2)
                row.append(i)
                la[i] = (u, h)
            striprows.append(row)
        for j in range(28):
            strip(lash, striprows[j], striprows[j + 1], la, lash_id)
        brow = Part("Eyebrow." + code)
        parts.append(brow)
        bcomp = 40 if left else 38
        bf = np.flatnonzero(islands == bcomp)
        sv = sorted({k for i in bf for k in faces[i]})
        qq = px(v[sv])
        raw_trace = (
            np.vstack([project(s["points_xy_px"]) for s in mark["brow"]["segments"]])
            if mark["brow"]["segments"]
            else None
        )
        if raw_trace is not None:
            line = np.array(
                [
                    [qq[a, 0].mean(), qq[a, 1].mean()]
                    for a in np.array_split(np.argsort(qq[:, 0]), 8)
                ]
            )
            delta = np.median(
                raw_trace[:, 1] - np.interp(raw_trace[:, 0], line[:, 0], line[:, 1])
            )
            delta = np.clip(delta, -12, 12)
        else:
            delta = 0.0
        bm = {}
        other = eye["image_right" if left else "image_left"]
        otherseg = [project(s["points_xy_px"]) for s in other["brow"]["segments"]]
        traces = [] if raw_trace is None else [raw_trace]
        for trace in otherseg:
            trace[:, 0] = 580 - trace[:, 0]
            traces.append(trace)
        allb = np.vstack(traces) if traces else None
        for k in sv:
            q = px(v[k])
            dz = delta
            if allb is not None and raw_trace is not None:
                weights = np.exp(-(((allb[:, 0] - q[0]) / 14) ** 2))
                strength = min(1, float(weights.sum() / 1.5))
                dy_obs = np.sum(
                    weights
                    * (allb[:, 1] - np.interp(allb[:, 0], line[:, 0], line[:, 1]))
                ) / max(1e-9, weights.sum())
                dz = delta * (1 - strength) + strength * np.clip(dy_obs, -13, 13)
            q[1] += dz
            z = v[k, 1] - 0.0004
            pos = point(*q, z)
            i = brow.vert(pos)
            brow.deform(i, "Raise." + code, pos + [0, -0.0005, 0.006])
            bm[k] = i
        for fi in bf:
            brow.face([bm[k] for k in faces[fi]], fuv[fi], brow_id)
    for ob0 in list(scene.objects):
        if ob0.type in ("MESH", "ARMATURE"):
            bpy.data.objects.remove(ob0, do_unlink=True)
    objects = [p.object(mats) for p in parts]
    rig = bpy.data.objects.new("Witch • eye controls", None)
    scene.collection.objects.link(rig)
    rig.empty_display_type = "PLAIN_AXES"
    rig.empty_display_size = 0.015
    rig.location = (0, 0, 0)
    for code in ("L", "R"):
        rig["Blink." + code] = 0.0
        rig["Raise." + code] = 0.0
        for nm in ("Blink.", "Raise."):
            rig.id_properties_ui(nm + code).update(min=0, max=1)
    for nm in ["Gaze.X", "Gaze.Z"]:
        rig[nm] = 0.0
        rig.id_properties_ui(nm).update(min=-1, max=1)
    for obj in objects:
        if not obj.data.shape_keys:
            continue
        for k in list(obj.data.shape_keys.key_blocks)[1:]:
            var = k.driver_add("value").driver
            if k.name.startswith("Surface."):
                _, gx, gz = k.name.split(".")
                bindings = [("x", "Gaze.X"), ("z", "Gaze.Z")]
                var.expression = f"max(0,1-abs(x-({gx})))*max(0,1-abs(z-({gz})))"
            else:
                bindings = [("b", k.name.replace("Arc.", "Blink."))]
                var.expression = "4*b*(1-b)" if k.name.startswith("Arc.") else "b"
            for symbol, prop in bindings:
                v0 = var.variables.new()
                v0.name = symbol
                v0.type = "SINGLE_PROP"
                v0.targets[0].id = rig
                v0.targets[0].data_path = f'["{prop}"]'
    for f, l, r, g, h in [
        (1, 0, 0, 0, 0),
        (8, 0, 0, 0, 0),
        (14, 0.5, 0.5, 0, 0),
        (19, 1, 1, 0, 0),
        (22, 1, 1, 0, 0),
        (28, 0, 0, 0, 0),
        (34, 0, 0, 1, 0.65),
        (42, 0.5, 0.5, 1, 0.65),
        (48, 1, 1, 1, 0.65),
        (51, 1, 1, 1, 0.65),
        (58, 0, 0, 1, 0.65),
        (65, 0, 0, 0, 0),
        (71, 1, 0, 0, 0),
        (76, 0, 0, -1, -0.65),
        (84, 0, 0, 0, 0),
    ]:
        for nm, val in [("Blink.L", l), ("Blink.R", r), ("Gaze.X", g), ("Gaze.Z", h)]:
            rig[nm] = float(val)
            rig.keyframe_insert(data_path='["' + nm + '"]', frame=f)
    for f, val in [(1, 0), (58, 0), (67, 1), (72, 1), (84, 0)]:
        rig["Raise.R"] = float(val)
        rig.keyframe_insert(data_path='["Raise.R"]', frame=f)
    scene.frame_start = 1
    scene.frame_end = 84
    scene.render.fps = 24
    bpy.ops.object.select_all(action="DESELECT")
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig

    def aim(angle):
        c = Vector((0, -0.073, 1.255))
        theta = math.radians(angle)
        d = Vector((math.sin(theta), -math.cos(theta), 0))
        cam = scene.camera
        cam.location = c + 1.1 * d
        cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        cam.data.type = "ORTHO"
        cam.data.ortho_scale = 0.208

    scene.render.resolution_x = 800
    scene.render.resolution_y = 450
    scene.render.resolution_percentage = 100
    scene.cycles.samples = 9
    scene.render.filepath = "//eye-preview.png"
    scene.frame_set(1)
    aim(0)
    bpy.context.view_layer.update()
    for obj in objects:
        obj["role"] = obj.name
    rig["method"] = (
        "Image-conditioned ring compiler + MoGe relative depth; authored carrier and optics; no TOPOS decoder or borrowed blink keys."
    )
    for c, (row, k) in contact_checks.items():
        base = np.array(shell.v)
        delta = shell.moves[k]
        top = base[row[:17]] + np.array([delta[j] for j in row[:17]])
        ix = [row[0], *row[:16:-1], row[16]]
        bottom = base[ix] + np.array([delta[j] for j in ix])
        err = float(np.linalg.norm(top - bottom, axis=1).max())
        assert err < 1e-6
        report[c]["closed_rim_max_gap_mm"] = err * 1000
    bpy.context.preferences.filepaths.save_version = 0
    scene.view_settings.view_transform = "Standard"
    bpy.ops.wm.save_as_mainfile(
        filepath=str(a.out / "Witch_EyeRig.blend"), compress=True
    )
    for name, angle, frame in [
        ("neutral", 0, 1),
        ("half", 0, 14),
        ("closed", 0, 19),
        ("three-quarter", 35, 1),
        ("three-quarter-half", 35, 42),
        ("three-quarter-closed", 35, 48),
        ("wink", 0, 71),
    ]:
        scene.frame_set(frame)
        aim(angle)
        bpy.context.view_layer.update()
        scene.render.filepath = str(a.out / (name + ".png"))
        bpy.ops.render.render(write_still=True)
    (a.out / "build.json").write_text(
        json.dumps(
            {
                "donor": str(donor),
                "donor_sha256": DONOR,
                "image_sha256": data["image"]["sha256"],
                "obs_sha256": sha(a.obs),
                "depth_sha256": sha(a.depth),
                "method": "welded image-conditioned new lid topology + analytic blink and learned visible-surface depth; donor facial carrier, ocular material and optical islands; no trained eye mesh decoder",
                "new_skin_faces": len(shell.faces) - len(kept),
                "retained_carrier_faces": len(kept),
                "objects": [o.name for o in objects],
                "eyes": report,
            },
            indent=2,
        ),
        encoding="utf8",
    )


if __name__ == "__main__":
    main()
