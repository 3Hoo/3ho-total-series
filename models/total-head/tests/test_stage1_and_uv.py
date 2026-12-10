"""Pure numerical/graph unit tests for Option C Stage 1 bridge & Phase 2 Post-AR UV Seam Edge-GNN."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.ar.stage1_bridge import load_stage1_mesh, sample_canonical_point_cloud, triangulate_padded_faces  # noqa: E402
from total_head.uv.edge_gnn import EDGE_FEAT_DIM, UVSeamEdgeGNN, build_edge_graph  # noqa: E402


class TestStage1AndUV(unittest.TestCase):
    def test_stage1_gltf_axis_conversion_and_vectorized_sampling(self) -> None:
        import trimesh

        # Symmetric cube/octa-prism in glTF coords (+Y up, +Z front): front point at (0, 0, +1.0), top at (0, +1.0, 0)
        v_gltf = np.array(
            [
                [-0.5, -0.5, -0.5],
                [0.5, -0.5, -0.5],
                [0.5, 0.5, -0.5],
                [-0.5, 0.5, -0.5],
                [-0.5, -0.5, 1.0],
                [0.5, -0.5, 1.0],
                [0.5, 0.5, 1.0],
                [-0.5, 0.5, 1.0],
            ],
            dtype=np.float32,
        )
        tris = np.array(
            [
                [0, 2, 1], [0, 3, 2],
                [4, 5, 6], [4, 6, 7],
                [0, 1, 5], [0, 5, 4],
                [2, 3, 7], [2, 7, 6],
                [1, 2, 6], [1, 6, 5],
                [3, 0, 4], [3, 4, 7],
            ],
            dtype=np.int32,
        )
        mesh = trimesh.Trimesh(vertices=v_gltf, faces=tris, process=False)
        with tempfile.TemporaryDirectory() as td:
            glb_p = Path(td) / "test_head.glb"
            mesh.export(str(glb_p))
            v_c, t_c = load_stage1_mesh(glb_p, up_axis="auto", yaw_deg=0.0)
            # In canonical Blender space (+Z up, -Y front), +Z_gltf=1.0 becomes minimum Y (-Y)!
            self.assertEqual(len(v_c), len(v_gltf))
            self.assertLess(float(v_c[4:, 1].mean()), -0.5)
            self.assertGreater(float(v_c[:4, 1].mean()), 0.5)
            self.assertLessEqual(float(np.abs(v_c).max()), 1.0)

            pc = sample_canonical_point_cloud(v_c, t_c, n_pts=512, seed=7)
            self.assertEqual(pc.shape, (512, 6))
            norms = np.linalg.norm(pc[:, 3:6], axis=1)
            np.testing.assert_allclose(norms, np.ones(512, dtype=np.float32), atol=1e-5)

            # Check vectorized padded quad triangulation matches tri count = 2 per quad
            quad_faces = np.array([[0, 1, 2, 3], [4, 5, 6, -1]], dtype=np.int32)
            tri_out = triangulate_padded_faces(quad_faces)
            self.assertEqual(tri_out.shape, (3, 3))

    def test_uv_seam_edge_gnn_graph_and_backward(self) -> None:
        # Pure numerical 4x4 open curved grid (quad + tri)
        xs = np.linspace(-0.6, 0.6, 5, dtype=np.float32)
        zs = np.linspace(-0.7, 0.7, 5, dtype=np.float32)
        verts = []
        for z in zs:
            for x in xs:
                verts.append([x, -0.4 + 0.3 * (x * x) + 0.1 * (z * z), z])
        faces = []
        for iz in range(4):
            for ix in range(4):
                v0 = iz * 5 + ix
                if ix == 3 and iz == 0:
                    faces.append([v0, v0 + 1, v0 + 6, -1])
                    faces.append([v0, v0 + 6, v0 + 5, -1])
                else:
                    faces.append([v0, v0 + 1, v0 + 6, v0 + 5])
        v_arr = np.asarray(verts, dtype=np.float32)
        f_arr = np.asarray(faces, dtype=np.int32)

        g = build_edge_graph(v_arr, f_arr)
        n_e = len(g["edges"])
        self.assertGreater(n_e, 20)
        self.assertEqual(EDGE_FEAT_DIM, 22)
        self.assertEqual(g["edge_feats"].shape, (n_e, EDGE_FEAT_DIM))
        self.assertTrue(np.all(np.isfinite(g["edge_feats"])))
        self.assertEqual(g["adj_src"].shape, g["adj_dst"].shape)
        self.assertEqual(g["edge_face_pairs"].shape, (n_e, 2))
        self.assertEqual(g["sym_edge_idx"].shape, (n_e,))

        net = UVSeamEdgeGNN(
            in_dim=EDGE_FEAT_DIM, dim=64, n_layers=3, dropout=0.0, global_attn_every=3, n_heads=4
        )
        dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        net = net.to(dev)
        ef = torch.from_numpy(g["edge_feats"]).to(dev)
        asrc = torch.from_numpy(g["adj_src"]).to(dev)
        adst = torch.from_numpy(g["adj_dst"]).to(dev)
        efp = torch.from_numpy(g["edge_face_pairs"]).to(dev)
        tgt = torch.zeros(n_e, device=dev)
        tgt[:4] = 1.0

        logits, adj_cos, interior_e = net(
            ef, asrc, adst, edge_face_pairs=efp, num_faces=len(f_arr), return_chart_sim=True
        )
        self.assertEqual(logits.shape, (n_e,))
        self.assertEqual(adj_cos.shape[0], int(interior_e.sum().item()))
        loss = torch.nn.functional.binary_cross_entropy_with_logits(logits, tgt) + 0.1 * adj_cos.pow(2).mean()
        self.assertTrue(torch.isfinite(loss))
        loss.backward()
        gsum = sum(p.grad.abs().sum().item() for p in net.parameters() if p.grad is not None)
        self.assertGreater(gsum, 0.0)
        chart_grad = sum(p.grad.abs().sum().item() for p in net.chart_proj.parameters() if p.grad is not None)
        self.assertGreater(chart_grad, 0.0)
        attn_grad = sum(p.grad.abs().sum().item() for p in net.global_blocks.parameters() if p.grad is not None)
        self.assertGreater(attn_grad, 0.0)

        # Verify bf16 autocast forward+backward parity (ensures index_add_ dtypes match)
        net.zero_grad(set_to_none=True)
        with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=(dev.type == "cuda")):
            logits_b, adj_cos_b, _ = net(
                ef, asrc, adst, edge_face_pairs=efp, num_faces=len(f_arr), return_chart_sim=True
            )
            loss_b = (
                torch.nn.functional.binary_cross_entropy_with_logits(logits_b.float(), tgt)
                + 0.1 * adj_cos_b.float().pow(2).mean()
            )
        self.assertTrue(torch.isfinite(loss_b))
        loss_b.backward()
        self.assertGreater(sum(p.grad.abs().sum().item() for p in net.parameters() if p.grad is not None), 0.0)

    def test_tiny_uv_island_merge(self) -> None:
        from total_head.uv.unwrap_blender import _face_charts_from_seams, _merge_tiny_uv_islands

        # Component A (faces 0..14) + 1-face pocket (face 15 separated by seams) + disconnected component B (faces 16..18)
        efp = []
        for fi in range(15):
            efp.append([fi, fi + 1])
        efp.append([16, 17])
        efp.append([17, 18])
        efp_arr = np.asarray(efp, dtype=np.int32)
        probs = np.full(len(efp_arr), 0.1, dtype=np.float32)
        sel = np.zeros(len(efp_arr), dtype=bool)
        sel[14] = True  # enclose 1-face pocket at face 15
        probs[14] = 0.6

        merged_sel = _merge_tiny_uv_islands(19, efp_arr, probs, sel, min_island_faces=4)
        _, charts = _face_charts_from_seams(19, efp_arr, merged_sel)
        self.assertEqual(len(charts), 2)
        self.assertFalse(bool(merged_sel[14]))


if __name__ == "__main__":
    unittest.main()
