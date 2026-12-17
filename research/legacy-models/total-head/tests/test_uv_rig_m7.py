"""Tensor checks on sampled Stage-1 StyleB curves, not a character or scene fixture."""

import ast
import itertools
from pathlib import Path

import numpy as np
import pytest
import shapely
from scipy.sparse.csgraph import dijkstra

from total_head.retopo_m7 import rig_and_organs_m7 as rig
from total_head.retopo_m7 import uv_auto, validate_skin_procedural_m7

UP = (
    np.array(
        [
            [169, -546, 0],
            [190, -544, 28],
            [224, -541, 49],
            [247, -538, 59],
            [271, -535, 61],
            [304, -533, 55],
            [339, -525, 48],
            [374, -511, 29],
            [396, -496, 14],
            [431, -460, -12],
        ]
    )
    / 1000
)
LOW = (
    np.array(
        [
            [169, -546, 0],
            [191, -546, -41],
            [214, -543, -71],
            [236, -538, -88],
            [259, -531, -100],
            [282, -525, -106],
            [304, -518, -106],
            [339, -503, -97],
            [374, -485, -81],
            [396, -472, -60],
            [418, -466, -30],
            [431, -460, -12],
        ]
    )
    / 1000
)
LIP = (
    np.array(
        [
            [-194, -557, -438],
            [-136, -578, -433],
            [-79, -633, -427],
            [-19, -667, -429],
            [38, -659, -428],
            [98, -613, -429],
            [155, -571, -435],
            [195, -556, -439],
        ]
    )
    / 1000
)
LOWER = (
    np.array(
        [
            [-194, -557, -438],
            [-156, -567, -442],
            [-116, -582, -444],
            [-78, -616, -447],
            [-39, -634, -449],
            [-1, -637, -449],
            [39, -635, -448],
            [78, -613, -448],
            [117, -578, -445],
            [155, -567, -443],
            [195, -556, -439],
        ]
    )
    / 1000
)
SOCKET = (
    np.array(
        [
            [
                [0, -89, -948],
                [57, -85, -949],
                [113, -59, -951],
                [168, -3, -952],
                [220, 89, -952],
                [206, 213, -930],
                [158, 296, -920],
                [86, 332, -915],
                [0, 338, -914],
            ],
            [
                [-2, -100, -906],
                [59, -94, -905],
                [117, -68, -903],
                [173, -11, -904],
                [230, 89, -902],
                [217, 216, -905],
                [161, 302, -906],
                [89, 335, -904],
                [10, 350, -902],
            ],
            [
                [-11, -140, -828],
                [70, -133, -830],
                [128, -87, -829],
                [198, -23, -830],
                [227, 88, -829],
                [231, 226, -830],
                [166, 302, -829],
                [91, 353, -829],
                [0, 361, -828],
            ],
            [
                [1, -142, -771],
                [82, -159, -769],
                [140, -99, -768],
                [190, -18, -770],
                [219, 85, -771],
                [230, 228, -768],
                [177, 321, -767],
                [83, 328, -769],
                [5, 358, -767],
            ],
        ]
    )
    / 1000
)


def tensors(n, mouths=1):
    verts, faces, interior = [], [], []

    def band(samples, depth=0):
        r, p = samples.shape[:2]
        indices = sum(map(len, verts)) + np.arange(p * r).reshape(r, p)
        verts.append(samples.reshape(-1, 3))
        for j, (a, b) in enumerate(itertools.pairwise(indices)):
            faces.extend(np.column_stack((a, np.roll(a, -1), np.roll(b, -1), b)))
            interior.extend([j < depth] * p)
        return indices

    collar = band(np.concatenate([SOCKET, SOCKET[:, -2:0:-1] * [-1, 1, 1]], axis=1))

    def port(u, l, kind):
        q = np.vstack((u, l[-2:0:-1]))
        oral = kind == "lip"
        s = 1 if oral else 0.64
        outward = q - q.mean(0)
        outward[:, 1] *= 0.3
        outward[:, 2] *= 4 if oral else 1
        outer = [q + t * outward for t in (0, 0.16, 0.35, 0.56)]
        inner = []
        for t in [0.1, 0.25, 0.45, 0.65, 0.86, 1] if oral else [0.12, 0.23]:
            row = q + t * np.array([0, 0.17 * s, 0])
            if oral:
                row[:, 0] *= 1 - 0.48 * t
                row[:, 2] += (q[:, 2] - q[:, 2].mean()) * 4 * t
            inner.append(row)
        ids = band(np.stack(inner[::-1] + outer), len(inner))
        rings = ids[len(inner) :]
        return {
            "rings": np.roll(rings, 4, axis=1),
            "cuff_rings": np.roll(ids[: len(inner)][::-1], 4, axis=1),
            "upper_" + kind: rings[0, : len(u)],
            "lower_" + kind: np.r_[rings[0, 0], rings[0, : len(u) - 2 : -1]],
        }

    eyes = []
    for j, side in enumerate(["C"] if n == 1 else ["L", "R", "C"][:n]):

        def transform(x, side=side):
            if side == "C":
                return (x - [0.264, -0.265, -0.022]) * 0.62 + [0, -0.32, 0.36]
            return x * ([-1, 1, 1] if side == "R" else [1, 1, 1])

        scale = 0.62 if side == "C" else 1
        eye = port(transform(UP), transform(LOW), "lid")
        center = transform(np.array([0.264, -0.265, -0.022]))
        eye.update(
            name=f"eye_{side}",
            side=side,
            eyeball_center_3d=center,
            eyeball_radius=0.24 * scale,
            iris_forward_dir_3d=np.array([0, -1, 0]),
            iris_radius=0.09 * scale,
            pupil_radius=0.03 * scale,
            iris_center_3d=center + [0, -0.22 * scale, 0],
            eye_rgba=np.full((16, 16, 4), j + 1, np.uint8),
            lash_upper_ctrl_3d=transform(UP[::3]),
            lash_upper_width=np.array([0.002, 0.01, 0.012, 0.002]) * scale,
        )
        eyes.append(eye)

    def lip(a):
        return np.column_stack(
            [np.interp(np.linspace(-0.194, 0.195, 13), a[:, 0], col) for col in a.T]
        )

    mouth_list = (
        [{"name": "mouth_0", **port(lip(LIP), lip(LOWER), "lip")}] if mouths else []
    )
    v = np.vstack(verts)
    rng = np.random.default_rng(94)
    idx = rng.permutation(len(v))
    for p in eyes + mouth_list:
        for k in (
            "rings",
            "cuff_rings",
            "upper_lid",
            "lower_lid",
            "upper_lip",
            "lower_lip",
        ):
            if k in p:
                p[k] = idx[p[k]]
    f = idx[np.array(faces)]
    inside = np.array(interior)
    order = rng.permutation(len(f))
    g = {
        "v": v[np.argsort(idx)],
        "f": f[order],
        "inside": inside[order],
        "cuff": np.unique(
            np.concatenate([p["cuff_rings"].ravel() for p in eyes + mouth_list])
        ),
        "eyes": eyes,
        "mouths": mouth_list,
        "neck": idx[collar[0]],
        "seam_hint_edges": idx[collar[:2, 8]][None],
    }
    validate_skin_procedural_m7(g)
    return g


def test_zero_external_topology():
    for module in (rig, uv_auto):
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert not node.level
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                paths = (
                    [node.module]
                    if isinstance(node, ast.ImportFrom)
                    else [a.name for a in node.names]
                )
                assert all(
                    p.split(".")[0]
                    in {
                        "numpy",
                        "scipy",
                        "pathlib",
                        "sys",
                        "tempfile",
                        "subprocess",
                        "os",
                        "collections",
                        "PIL",
                        "bpy",
                        "shapely",
                        "total_core",
                    }
                    for p in paths
                )
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not any(
                    word in node.value.lower() for word in ("masters", "mint_v1")
                )
            if isinstance(node, ast.Call):
                name = ast.unparse(node.func)
                assert name not in {
                    "open",
                    "__import__",
                    "eval",
                    "exec",
                    "importlib.import_module",
                }
                if name == "np.load":
                    assert isinstance(node.args[0], ast.BinOp)
                    assert node.args[0].right.value in {"input.npz", "unwrap.npz"}


@pytest.mark.parametrize("n", [2, 3])
def test_uv_blender(n):
    g = tensors(n)
    if n == 3:
        del g["seam_hint_edges"]
    chart, stats = uv_auto.unwrap_procedural_skin_uv(g)
    assert stats["posterior_edges"] == len(SOCKET) - 1
    assert chart.shape == (len(g["f"]), 4, 2)
    assert chart.min() >= 0.02 and chart.max() <= 0.98
    assert stats["new_uv_flips"] == stats["overlaps"] == 0
    assert stats["td_front"] / stats["td_back"] == pytest.approx(1.4, abs=1e-4)
    edges = np.roll(chart, -1, axis=1) - chart
    assert (
        np.linalg.det(np.stack((edges, np.roll(edges, -1, axis=1)), axis=2)) > 0
    ).all()
    poly = shapely.polygons(chart)
    assert shapely.area(shapely.union_all(poly)) == pytest.approx(
        shapely.area(poly).sum(), abs=1e-8
    )
    assert (
        stats["methods"].get("CONFORMAL", 0)
        + stats["methods"].get("MINIMUM_STRETCH", 0)
        > 0
    )
    assert stats["methods"].get("intrinsic", 0) < 0.05 * len(chart)


@pytest.mark.parametrize("n", [1, 2, 3])
def test_lids_and_gaze(n):
    g = tensors(n, mouths=n != 1)
    if n != 2:
        g["eyes"][-1]["eye_rgba"] = None
    result = rig.build_organs_and_rig_m7({}, g)
    if n != 2:
        image = result["Eye_Extra"][0]["rgba"]
        assert image.shape == (512, 512, 4)
        assert image[256, 256, 0] < image[0, 0, 0]
    assert len(result["Eye_Extra"]) == int(n != 2)
    assert (result["Oral"] is None) == (n == 1)
    assert len(result["Eyebrow_Eyelash"]["sections"]) == 3 * n
    assert result["channels"] == (
        "Blink_L",
        "Blink_R",
        "JawOpen",
        "Smile_L",
        "Smile_R",
        "BrowUp",
        "LookLeft",
        "LookRight",
        "LookUp",
        "LookDown",
    )
    assert tuple(result["slots"]) == (
        "Skin",
        "Eye_L",
        "Eye_R",
        "Eyebrow_Eyelash",
        "Oral",
    )
    skin = result["Skin"]
    for part in result["slots"].values():
        if part is None:
            continue
        assert part["keys"].shape == (10, len(part["v"]), 3)
        assert part["f"].shape[1] == 4 and np.isfinite(part["keys"]).all()
        pts = part["v"][part["f"]]
        assert (
            np.linalg.norm(
                np.cross(pts[:, 2] - pts[:, 0], pts[:, 3] - pts[:, 1]), axis=1
            ).min()
            > 1e-10
        )
        if part is not skin:
            assert part["uv"].shape == (len(part["f"]), 4, 2)
    for globe in [result["Eye_L"], result["Eye_R"], *result["Eye_Extra"]]:
        if globe is None:
            continue
        f = globe["f"]
        edges = np.stack((f, np.roll(f, 1, axis=1)), axis=-1).reshape(-1, 2)
        _, incidence = np.unique(np.sort(edges, axis=1), axis=0, return_counts=True)
        assert (incidence == 2).all()
        radius = np.linalg.norm(globe["uv"] - 0.5, axis=2)
        pivot = globe["sections"][0][-1]
        depth = (globe["v"][f] - pivot) @ [0, -1, 0]
        assert depth[radius < 0.001].max() < depth[np.isclose(radius, 0.26)].min()
    for eye in g["eyes"]:
        u, l = eye["upper_lid"], eye["lower_lid"]
        slot = "Eye_R" if eye["side"] == "R" else "Eye_L"
        globe = result["slots"][slot]
        _, start, stop, center = next(
            s for s in globe["sections"] if s[0] == eye["name"]
        )
        rest = globe["v"][start:stop]
        dist = np.linalg.norm(rest - center, axis=1)
        moved = rig.pose_part_m7(globe, {"LookLeft": 0.62, "LookDown": 0.83})[
            start:stop
        ]
        np.testing.assert_allclose(np.linalg.norm(moved - center, axis=1), dist)
        assert dist.max() <= eye["eyeball_radius"] + 1e-10
        assert dist.max() > eye["eyeball_radius"] * 0.87
        for left, right in [(1, 0), (0, 1), (1, 1), (0.35, 0.76)]:
            pose = rig.pose_part_m7(skin, {"Blink_L": left, "Blink_R": right})
            amount = {"L": left, "R": right, "C": max(left, right)}[eye["side"]]
            idx = np.r_[u, l]
            np.testing.assert_allclose(
                pose[idx],
                g["v"][idx] + amount * skin["keys"][int(eye["side"] == "R"), idx],
            )
            if amount == 1:
                delta = pose[l, None] - pose[u[:-1]]
                segments = np.diff(pose[u], axis=0)
                t = np.clip((delta * segments).sum(-1) / (segments**2).sum(-1), 0, 1)
                assert (
                    np.linalg.norm(delta - t[:, :, None] * segments, axis=2)
                    .min(1)
                    .max()
                    < 1e-10
                )
                assert np.linalg.norm(pose[idx] - center, axis=1).min() > dist.max()


def _assert_disjoint(a, b):
    from scipy.spatial import cKDTree

    def bounds(tri):
        center = tri.mean(1)
        return center, np.linalg.norm(tri - center[:, None], axis=2).max(1)

    ac, ar = bounds(a)
    bc, br = bounds(b)
    candidates = cKDTree(bc).query_ball_point(ac, ar + br.max())
    i = np.repeat(np.arange(len(a)), list(map(len, candidates)))
    if not len(i):
        return
    j = np.concatenate(candidates).astype(int)
    keep = ((a[i].max(1) >= b[j].min(1)) & (a[i].min(1) <= b[j].max(1))).all(1)
    p, q = a[i[keep]], b[j[keep]]
    e = np.roll(p, 1, axis=1) - p
    f = np.roll(q, 1, axis=1) - q
    axes = np.concatenate(
        (
            np.cross(e[:, 0], e[:, 1])[:, None],
            np.cross(f[:, 0], f[:, 1])[:, None],
            np.cross(e[:, :, None], f[:, None]).reshape(len(p), 9, 3),
        ),
        axis=1,
    )
    left = p @ axes.transpose(0, 2, 1)
    right = q @ axes.transpose(0, 2, 1)
    separate = (left.max(1) < right.min(1)) | (right.max(1) < left.min(1))
    assert separate.any(1).all()


def test_no_poke_through_on_both_quad_diagonals():
    result = rig.build_organs_and_rig_m7({}, tensors(3))
    for weights in (
        {},
        {"Blink_L": 0.9},
        {"Blink_L": 1, "Blink_R": 1},
        {"BrowUp": 1},
        {"Smile_L": 1},
        {"Smile_L": 1, "Smile_R": 1},
        {"JawOpen": 1},
        {"JawOpen": 1, "Smile_L": 1, "Smile_R": 1},
    ):

        def triangles(part, weights=weights):
            corners = rig.pose_part_m7(part, weights)[part["f"]]
            edges = np.roll(corners, -1, axis=1) - corners
            normals = np.cross(edges, np.roll(edges, 1, axis=1))
            assert ((normals * np.roll(normals, 2, axis=1)).sum(-1) > 0).all()
            return corners[:, [0, 1, 2, 0, 2, 3, 0, 1, 3, 1, 2, 3]].reshape(-1, 3, 3)

        skin = triangles(result["Skin"])
        if not weights or "Blink_L" in weights or "BrowUp" in weights:
            _assert_disjoint(skin, triangles(result["Eyebrow_Eyelash"]))
            _assert_disjoint(skin, triangles(result["slots"]["Eye_L"]))
        if not weights or "Smile_L" in weights or "JawOpen" in weights:
            _assert_disjoint(skin, triangles(result["Oral"]))


def test_geodesic_falloff_and_oral_motion():
    g = tensors(3)
    result = rig.build_organs_and_rig_m7({}, g)
    skin = result["Skin"]
    assert not np.any(skin["keys"][:, g["neck"]])
    weights = skin["weights"]
    np.testing.assert_allclose(weights.sum(1), 1)
    assert (weights[g["neck"], 0] == 1).all()
    dist = dijkstra(rig._graph(g["v"], g["f"]), indices=g["neck"], min_only=True)
    assert (np.diff(weights[np.argsort(dist), 0]) <= 1e-12).all()
    assert np.count_nonzero((weights[:, 0] > 0) & (weights[:, 0] < 1)) > 16
    for eye in g["eyes"]:
        motion = skin["keys"][int(eye["side"] == "R"), eye["rings"]]
        assert (np.diff(np.linalg.norm(motion, axis=-1), axis=0) <= 1e-10).all()
    mouth = g["mouths"][0]
    u, l = mouth["upper_lip"], mouth["lower_lip"]
    smile = rig.pose_part_m7(skin, {"Smile_L": 1, "Smile_R": 1})
    np.testing.assert_allclose(smile[u], smile[l], atol=1e-12)
    jaw = rig.pose_part_m7(skin, {"JawOpen": 1})
    assert (jaw[u, 2] - jaw[l, 2]).max() > 0.11
    oral = result["Oral"]
    for name, a, b, _ in oral["sections"]:
        if name.endswith(("LowerTeeth", "Tongue")):
            assert oral["keys"][2, a:b, 2].mean() < -0.03
            assert np.any(oral["keys"][3:5, a:b])
    for pose in ({"Smile_L": 1, "Smile_R": 1}, {"JawOpen": 1}, {}):
        p = rig.pose_part_m7(oral, pose)
        surface = rig.pose_part_m7(skin, pose)
        assert p[:, 1].min() > surface[np.r_[u, l], 1].min()
