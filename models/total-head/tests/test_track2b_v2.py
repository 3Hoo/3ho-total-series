"""Unit tests for Track 2B v2: PartSegGNN face graph, bf16 symmetry fusion, loop thinning, and QuadWild .sharp export."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head.retopo.loop_thinning import export_quadwild_sharp, thin_feature_loops  # noqa: E402
from total_head.retopo.part_seg_gnn import FACE_FEAT_DIM, NUM_HEAD_PARTS, PartSegGNN, build_face_graph  # noqa: E402


def _make_uv_sphere_tris(n_lat: int = 16, n_lon: int = 24):
    verts = [[0.0, 0.0, 1.0]]
    for i in range(1, n_lat):
        phi = np.pi * i / n_lat
        for j in range(n_lon):
            th = 2.0 * np.pi * j / n_lon
            verts.append([np.sin(phi) * np.cos(th), np.sin(phi) * np.sin(th), np.cos(phi)])
    verts.append([0.0, 0.0, -1.0])
    v = np.asarray(verts, dtype=np.float32)

    tris = []
    for j in range(n_lon):
        jn = (j + 1) % n_lon
        tris.append([0, 1 + j, 1 + jn])
    for i in range(n_lat - 2):
        r0 = 1 + i * n_lon
        r1 = 1 + (i + 1) * n_lon
        for j in range(n_lon):
            jn = (j + 1) % n_lon
            th_mid = 2.0 * np.pi * (j + 0.5) / n_lon
            if np.cos(th_mid) >= 0.0:
                tris.append([r0 + j, r1 + j, r1 + jn])
                tris.append([r0 + j, r1 + jn, r0 + jn])
            else:
                tris.append([r0 + j, r1 + j, r0 + jn])
                tris.append([r1 + j, r1 + jn, r0 + jn])
    bot = len(v) - 1
    rl = 1 + (n_lat - 2) * n_lon
    for j in range(n_lon):
        jn = (j + 1) % n_lon
        tris.append([rl + j, bot, rl + jn])
    return v, np.asarray(tris, dtype=np.int32)


class TestTrack2Bv2(unittest.TestCase):
    def test_face_graph_and_part_seg_bf16_forward(self) -> None:
        v, tris = _make_uv_sphere_tris()
        g = build_face_graph(v, tris, compute_sym=True)
        self.assertEqual(g["face_feats"].shape, (len(tris), FACE_FEAT_DIM))
        self.assertGreater(float((g["sym_face_idx"] >= 0).mean()), 0.85)

        net = PartSegGNN(in_dim=FACE_FEAT_DIM, dim=32, n_layers=3, n_classes=NUM_HEAD_PARTS, global_attn_every=3, n_heads=4)
        dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        net = net.to(dev)
        ff = torch.from_numpy(g["face_feats"]).to(dev)
        asrc = torch.from_numpy(g["adj_src"]).to(dev)
        adst = torch.from_numpy(g["adj_dst"]).to(dev)
        with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=(dev.type == "cuda")):
            logits = net(ff, asrc, adst)
        self.assertEqual(tuple(logits.shape), (len(tris), NUM_HEAD_PARTS))
        self.assertTrue(bool(torch.isfinite(logits).all().item()))

    def test_loop_thinning_no_3cycles_and_quadwild_sharp_format(self) -> None:
        v, tris = _make_uv_sphere_tris()
        # Extract unique undirected edges
        e_set = set()
        for a, b, c in tris:
            for u, w in ((int(a), int(b)), (int(b), int(c)), (int(c), int(a))):
                e_set.add((min(u, w), max(u, w)))
        edges = np.asarray(sorted(e_set), dtype=np.int32)
        mids = 0.5 * (v[edges[:, 0]] + v[edges[:, 1]])
        # Thick band around equator |z| < 0.45
        probs = np.where(np.abs(mids[:, 2]) < 0.45, 0.90, 0.05).astype(np.float32)

        sel, _ = thin_feature_loops(v, edges, probs, quantile=0.70, min_prob=0.50, max_edges=100, min_comp_edges=2)
        self.assertGreater(int(sel.sum()), 4)
        # Check no 3-cycle triangles exist among thinned sharp edges
        adj = [set() for _ in range(len(v))]
        for a, b in edges[sel]:
            adj[int(a)].add(int(b))
            adj[int(b)].add(int(a))
        for a, b in edges[sel]:
            self.assertEqual(len(adj[int(a)] & adj[int(b)]), 0)

        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / "test.sharp"
            n_rec = export_quadwild_sharp(tris, edges, sel, sp)
            lines = sp.read_text(encoding="utf-8").splitlines()
            self.assertEqual(int(lines[0]), n_rec)
            self.assertEqual(len(lines) - 1, n_rec)
            for ln in lines[1:]:
                a_s, f_s, e_s = ln.split(",")
                self.assertEqual(a_s, "1")
                self.assertTrue(0 <= int(f_s) < len(tris))
                self.assertIn(int(e_s), (0, 1, 2))


if __name__ == "__main__":
    unittest.main()
