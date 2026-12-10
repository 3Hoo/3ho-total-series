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
        self.assertEqual(g["edge_feats"].shape, (n_e, EDGE_FEAT_DIM))
        self.assertTrue(np.all(np.isfinite(g["edge_feats"])))
        self.assertEqual(g["adj_src"].shape, g["adj_dst"].shape)

        net = UVSeamEdgeGNN(in_dim=EDGE_FEAT_DIM, dim=64, n_layers=3, dropout=0.0)
        dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        net = net.to(dev)
        ef = torch.from_numpy(g["edge_feats"]).to(dev)
        asrc = torch.from_numpy(g["adj_src"]).to(dev)
        adst = torch.from_numpy(g["adj_dst"]).to(dev)
        tgt = torch.zeros(n_e, device=dev)
        tgt[:4] = 1.0

        logits = net(ef, asrc, adst)
        self.assertEqual(logits.shape, (n_e,))
        loss = torch.nn.functional.binary_cross_entropy_with_logits(logits, tgt)
        self.assertTrue(torch.isfinite(loss))
        loss.backward()
        gsum = sum(p.grad.abs().sum().item() for p in net.parameters() if p.grad is not None)
        self.assertGreater(gsum, 0.0)


if __name__ == "__main__":
    unittest.main()
