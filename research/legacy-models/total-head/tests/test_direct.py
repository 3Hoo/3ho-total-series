"""Numeric tests only. No surrogate geometry, fixtures or external assets."""

import unittest

import numpy as np
import torch

from total_head.direct.joint import capacity, indices
from total_head.direct.model import digits, leave_one_out, pointers


class DirectTests(unittest.TestCase):
    def test_reject_unmatched_eye_maps(self):
        from total_head.direct.ocular import separate

        with self.assertRaisesRegex(ValueError, "Unexpected facial atlas"):
            separate({"source_sha256": "wrong"}, None, None, None)

    def test_blink_requires_a_paired_boundary(self):
        from total_head.direct.ocular import match_rims

        with self.assertRaisesRegex(ValueError, "Unexpected eye boundary"):
            match_rims(np.zeros((12, 9, 3)), np.zeros((9, 4)))

    def test_crown_band_features_are_local(self):
        from total_head.direct.crown_policy import standardize

        x = np.arange(64).reshape(8, 8) / 32.0
        result = standardize(x, np.zeros((4, 8)), np.ones((4, 8)))
        self.assertEqual(result.shape, (8, 36))
        for i, row in enumerate(result.reshape(8, 4, 9)):
            np.testing.assert_array_equal(row[i % 4], np.r_[1.0, x[i]])
            self.assertEqual(np.count_nonzero(np.delete(row, i % 4, axis=0)), 0)

    def test_invalid_blend_data(self):
        from total_head.direct.rig_bound import minimum

        with self.assertRaisesRegex(ValueError, "Invalid control array"):
            minimum(np.full((12, 9, 3), np.nan), None)
        with self.assertRaisesRegex(ValueError, "Invalid control array"):
            minimum(np.empty((0,)), None)

    def test_anime_action_replay(self):
        from total_head.direct.fit_sheet import train_policy

        rng = np.random.default_rng(771)
        x = rng.normal(size=(12, 5))
        group = np.arange(12) % 3
        values = rng.uniform(-1, 1, size=(12, 6))
        a, b, trace = train_policy(x, values, group)
        c, d, again = train_policy(x, values, group)
        np.testing.assert_array_equal(a, c)
        np.testing.assert_array_equal(b, d)
        self.assertEqual(trace, again)
        self.assertEqual(trace[-1]["step"], 600)
        self.assertGreater(np.linalg.norm(b - a), 0)
        self.assertGreater(trace[-1]["expected"], trace[0]["expected"])
        _, equal, _ = train_policy(x, np.ones_like(values), group)
        np.testing.assert_allclose(equal, np.zeros_like(equal), atol=1.0e-12)

    def test_anime_zero_action(self):
        from total_head.direct.sheet import candidates

        rng = np.random.default_rng(12)
        p = rng.normal(size=(4, 8, 3))
        p[:, 1, 0] = -p[:, 0, 0]
        actions = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]])
        result = candidates(p, np.ones((4, 10)), np.ones((4, 2)), actions)
        np.testing.assert_array_equal(result[:, 0], p)
        np.testing.assert_allclose(result[:, 1, 0, 0], 0.5)
        np.testing.assert_allclose(result[:, 1, 1, 0], -0.5)
        np.testing.assert_array_equal(result[:, 1, 2:], p[:, 2:])

    def test_metric_projection_robust_fit(self):
        from total_head.direct.fit_framing import fit
        from total_head.direct.framing import scales

        rng = np.random.default_rng(541)
        screen = rng.uniform(0.1, 2.5, (120, 10))
        screen[:, :2] += 2
        target = screen[:, :2] * [0.095, 0.109]
        target[5] *= 50
        groups = np.arange(len(screen)) % 3
        coeff, used = fit(screen, target, groups)
        self.assertTrue(used.all())
        predicted = scales(screen, {"framing_matrix": coeff})
        self.assertLess(np.max(abs(predicted - [0.095, 0.109])), 0.002)
        with self.assertRaises(ValueError):
            scales(screen, {"framing_matrix": np.full((3, 2), np.nan)})
        with self.assertRaises(ValueError):
            scales(screen[:, :8], {"framing_matrix": coeff})

    def test_tissue_projection_runs_once(self):
        from unittest.mock import patch

        from total_head.direct.transfer import apply_transfer

        data = np.arange(10, dtype=float)
        model = {"skin_candidate": True, "credits": np.array("[]")}
        with (
            patch("total_head.direct.transfer.adaptation", return_value=(None, 1, {})),
            patch("total_head.direct.transfer.constrained", return_value=(data, {})),
            patch(
                "total_head.direct.tissue.correct", return_value=(data + 1, {})
            ) as op,
        ):
            result, _ = apply_transfer(data, None, None, None, None, None, model)
        op.assert_called_once_with(data, None, None, None, model)
        np.testing.assert_equal(result, data + 1)

    def test_relative_depth_scale_and_offset(self):
        from total_head.direct.envelope import depth_features

        a = np.random.default_rng(149).normal(size=(96, 96))
        np.testing.assert_allclose(
            depth_features(a), depth_features(2.25 * a + 10.0), atol=1.0e-12
        )
        np.testing.assert_allclose(
            depth_features(a), depth_features(a[:, ::-1]), atol=1.0e-12
        )
        with self.assertRaises(ValueError):
            depth_features(np.zeros((96, 96)))
        with self.assertRaises(ValueError):
            depth_features(np.full((96, 96), np.nan))

    def test_depth_checkpoint_pin(self):
        from total_head.direct.depth_signal import checked

        with self.assertRaisesRegex(ValueError, "Wrong depth model revision"):
            checked({"depth_encoder": np.array("invalid")}, "cpu")

    def test_dental_action_rejects_unknown_layout(self):
        from total_head.direct.dentition import rows

        with self.assertRaisesRegex(ValueError, "oral driver"):
            rows(np.zeros((3, 7)))

    def test_dental_arch_index_partition(self):
        from total_head.direct.dentition import ORDER, rows

        np.testing.assert_array_equal(np.sort(ORDER), np.arange(16))
        # Consecutive token ids verify offsets without producing geometry.
        tokens = np.arange(12 * 5596 * 3, dtype=np.int32).reshape(12, 5596, 3)
        upper, lower = rows(tokens)
        np.testing.assert_array_equal(upper.reshape(12, -1, 3), tokens[:, 2996:3652])
        np.testing.assert_array_equal(lower.reshape(12, -1, 3), tokens[:, 3652:4308])
        self.assertTrue(np.shares_memory(upper, tokens))
        self.assertTrue(np.shares_memory(lower, tokens))

    def test_landmark_feature_response(self):
        from total_head.direct.fiducials import screen_features

        points = np.arange(10, dtype=float).reshape(5, 2)
        result = screen_features(points)
        self.assertEqual(result.shape, (10,))
        self.assertTrue(np.isfinite(result).all())
        np.testing.assert_allclose(result[:2], [-2.0, 7.0])
        np.testing.assert_allclose(screen_features(points + 1.0)[:2], result[:2])

    def test_facial_regression_kernel(self):
        from total_head.direct.fiducials import kernel

        x = np.arange(12, dtype=float).reshape(4, 3)
        y = kernel(x, x, np.ones(4))
        np.testing.assert_array_equal(y.diagonal(), np.ones(4))
        np.testing.assert_allclose(y, y.T)
        self.assertTrue((y >= 0.0).all())

    def test_contact_parallel_denominator(self):
        from total_head.direct.lip_contact import ratio

        with np.errstate(all="raise"):
            result = ratio(np.array([2.0, 1.0, -3.0]), np.array([4.0, 0.0, -3.0]))
        np.testing.assert_array_equal(result, [0.5, -1.0, 1.0])

    def test_artist_routing(self):
        from total_head.direct.evidence import source_mix

        c = np.eye(6, dtype=np.float32)
        self.assertEqual(source_mix(c[3], c, 0.2), 0.0)
        self.assertEqual(source_mix(c[5], c, 0.2), 1.0)
        self.assertEqual(source_mix(c[0] + c[4], c, 0.2), 0.0)
        self.assertEqual(source_mix(c[0] * 0, c, 0.2), 0.0)
        self.assertAlmostEqual(source_mix(3 * c[1] + 4 * c[4], c, 0.4), 0.5)
        for margin in [0.0, -1.0, np.nan]:
            with self.assertRaises(ValueError):
                source_mix(c[1], c, margin)
        with self.assertRaises(ValueError):
            source_mix(c[1], c[:4], 0.2)

    def test_policy_logits_and_numerical_limits(self):
        from total_head.direct.ring_policy import probability

        self.assertEqual(probability([0.5, -0.25], [1.0, 2.0]), 0.5)
        self.assertLess(probability([1.0], [-1.0e6]), 1.0e-12)
        self.assertGreater(probability([1.0], [1.0e6]), 1.0 - 1.0e-12)
        with self.assertRaises(ValueError):
            probability([1.0, 2.0], [1.0])

    def test_region_digests_use_exact_order(self):
        from total_head.direct.globe import checksum
        from total_head.direct.ring_policy import fingerprint

        token_ids = [1500, 13, 0, -1, 7, 200, 15]
        self.assertEqual(
            fingerprint(token_ids), checksum(np.array(token_ids, dtype=np.int32))
        )
        self.assertNotEqual(fingerprint(token_ids), fingerprint(reversed(token_ids)))

    def test_orbit_reference_requires_an_extent(self):
        from total_head.direct.orbits import ratio

        with self.assertRaises(ValueError):
            ratio(np.ones((8, 81, 3), dtype=np.float32))

    def test_globe_training_basis(self):
        from total_head.direct.globe import rig_basis

        values = torch.tensor(
            [
                [1.0, 0.0, 0.0, -1.0],
                [0.0, 2.0, 2.0, 1.0],
                [4.0, 1.0, 1.0, 0.0],
                [0.0, 0.0, 0.0, 0.0],
            ]
        )
        mean, basis, code = rig_basis(values, 3)
        torch.testing.assert_close(code @ basis + mean, values, atol=2e-6, rtol=2e-6)

    def test_globe_fold_protection(self):
        from total_head.direct.globe import bank

        with self.assertRaisesRegex(ValueError, "training only"):
            bank({}, "cpu", [0], [0, 2, 1], [0.0, 0.0, 0.0], begin=72, balanced=True)

    def test_globe_pose_advantage(self):
        from total_head.direct.globe import reward_pose

        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(2)
            logits = torch.zeros(6, 3, requires_grad=True)
            values = torch.arange(18.0).view(6, 3, 1, 1)
            loss, variation = reward_pose(
                logits, values, values, torch.ones(6, dtype=torch.long)
            )
            loss.backward()
            self.assertGreater(float(variation), 0)
            self.assertLess(float(logits.grad[:, 1].sum()), 0)

    def test_digit_roundtrip(self):
        for radix in (64, 128, 256):
            values = torch.arange(-1, radix**2 - 1)
            tokens = digits(values, radix)
            self.assertLess(int(tokens.max()), radix)
            self.assertTrue(torch.equal(pointers(tokens, radix), values))

    def test_rloo_gradient_and_constant_baseline(self):
        logits = torch.zeros((3, 2), requires_grad=True)
        rewards = torch.tensor([[0.0, 7.0], [1.0, 7.0], [2.0, 7.0]], requires_grad=True)
        loss = leave_one_out(logits.log_softmax(0), rewards)
        loss.backward()
        self.assertIsNone(rewards.grad)
        torch.testing.assert_close(
            logits.grad, torch.tensor([[0.25, 0.0], [0.0, 0.0], [-0.25, 0.0]])
        )
        with self.assertRaises(ValueError):
            leave_one_out(logits[:1], rewards[:1])

    def test_continuous_policy_gradient(self):
        from total_head.direct.shape_rl import sample_shape

        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(418)
            mu = torch.zeros(2, 69, requires_grad=True)
            actions, logp = sample_shape(mu)
            self.assertFalse(actions.requires_grad)
            self.assertEqual(tuple(logp.shape), (6, 2))
            reward = actions[..., 0] + actions[..., -1]
            leave_one_out(logp, reward).backward()
            self.assertTrue(torch.isfinite(mu.grad).all())
            self.assertLess(float(mu.grad[:, [0, -1]].sum()), 0.0)

    def test_control_basis_uses_only_training_rows(self):
        from total_head.direct.spatial import SpatialDecoder

        decoder = SpatialDecoder(2, rank=2)
        values = torch.arange(30, dtype=torch.float32).view(5, 6) / 30
        decoder.init_basis(values[:4])
        torch.testing.assert_close(decoder.mean, values[:4].mean(0))
        torch.testing.assert_close(
            decoder.basis.T @ decoder.basis,
            torch.cov(values[:4].T),
            atol=1e-6,
            rtol=1e-5,
        )

    def test_paired_weighting(self):
        from total_head.direct.continuous import weighted_mse

        x = torch.tensor([[[1.0], [0.0], [0.0]], [[0.0], [1.0], [1.0]]])
        errors = weighted_mse(x, torch.zeros_like(x), torch.tensor([0.5, 0.25, 0.25]))
        torch.testing.assert_close(errors, torch.full((2,), 0.5))

    def test_pose_normalization_is_shared(self):
        from total_head.direct.identity import normalize

        x = torch.arange(48, dtype=torch.float32).view(2, 2, 4, 3)
        y = normalize(x)
        self.assertEqual(y.abs().max().item(), 1.0)
        torch.testing.assert_close(y[0], y[1])
        torch.testing.assert_close(
            y[:, 1] - y[:, 0], torch.full_like(y[:, 0], 12 / 16.5)
        )

    def test_identity_split_keeps_both_views_together(self):
        from total_head.direct.identity import COUNT, DEV_END, TRAIN_END

        sets = [
            {i // 2 for i in range(a, b)}
            for a, b in ((0, TRAIN_END), (TRAIN_END, DEV_END), (DEV_END, COUNT))
        ]
        self.assertEqual(list(map(len, sets)), [96, 16, 16])
        self.assertEqual(len(set.union(*sets)), COUNT // 2)

    def test_profile_identity_and_gradient(self):
        from total_head.direct.anatomy import compose, profile

        # Tensor algebra only, no geometry fixture or connectivity.
        x = torch.linspace(-0.8, 0.8, 60, dtype=torch.float64).reshape(2, 2, 5, 3)
        target = profile(x[:, 0]).detach().requires_grad_(True)
        y = compose(x, 5, target)
        torch.testing.assert_close(y, x)
        y.square().sum().backward()
        self.assertTrue(torch.isfinite(target.grad).all())
        self.assertGreater(float(target.grad.abs().max()), 0)

    def test_blink_corrective_is_local(self):
        from total_head.direct.lid_mix import evaluate

        data = np.random.default_rng(14).normal(size=(12, 6, 5))
        mask = np.array([[1, 0], [0, 1], [0.6, 0.4], [0, 0]])
        for row, key in zip(np.eye(11), data[1:], strict=True):
            np.testing.assert_allclose(evaluate(data, row, mask), key)
        control = np.linspace(0.0, 1.0, 11)
        control[:2] = 1.0
        blink = evaluate(data, control * (np.arange(11) < 2), None)
        plain = evaluate(data, control, None)
        corrected = evaluate(data, control, mask)
        np.testing.assert_allclose(corrected[:3], blink[:3])
        np.testing.assert_allclose(corrected[3:], plain[3:])
        control[1] = 0.0
        unilateral = evaluate(data, control, mask)
        np.testing.assert_allclose(unilateral[0], data[1, 0])
        np.testing.assert_allclose(unilateral[1], evaluate(data, control, None)[1])

    def test_compound_replay(self):
        from total_head.direct.lid_mix import compound

        a = np.array(list(compound(190621, 32)))
        np.testing.assert_array_equal(a, list(compound(190621, 32)))
        self.assertEqual(a.shape, (32, 11))
        self.assertFalse(np.any(a[:, 5] * a[:, 6] + a[:, 7] * a[:, 8]))
        self.assertTrue(np.all((a >= 0.0) & (a <= 1.0)))

    def test_aperture_declines_incomplete_measurements(self):
        from total_head.direct.aperture import moments

        with self.assertRaisesRegex(ValueError, "Insufficient eye"):
            moments(np.zeros((48, 48), dtype=bool))
        with self.assertRaisesRegex(ValueError, "Invalid projected"):
            moments(np.zeros((13, 15), dtype=bool))

    def test_aperture_rejects_mixed_folds(self):
        from total_head.direct.aperture import build

        with self.assertRaisesRegex(ValueError, "Mismatched aperture"):
            build(
                None,
                None,
                None,
                {"credits": np.array("A")},
                None,
                {"credits": np.array("B")},
            )

    def test_aperture_no_local_response(self):
        from total_head.direct.aperture import observed

        self.assertIsNone(
            observed(np.zeros((1024, 24, 24), dtype=np.float32), np.zeros((1025, 16)))
        )

    def test_aperture_nonfinite_target(self):
        from total_head.direct.aperture import correct

        with self.assertRaisesRegex(ValueError, "Invalid aperture"):
            correct(None, None, None, None, None, np.array([0.42, np.nan, 0.01]))

    def test_profile_rejects_incompatible_heights(self):
        from total_head.direct.profile_fit import LEVELS, predict

        with self.assertRaisesRegex(ValueError, "section samples"):
            predict(None, {"levels": LEVELS[::-1]})

    def test_profile_rejects_mixed_training_credits(self):
        from total_head.direct.profile_fit import build

        with self.assertRaisesRegex(ValueError, "section fold"):
            build(
                None,
                None,
                None,
                {"credits": np.array("different")},
                {"credits": np.array("source")},
            )

    def test_profile_similarity_uses_training_band(self):
        from unittest.mock import patch

        from total_head.direct.profile_fit import confidence

        net = {"centers": np.array([[1.0, 0.0]]), "limits": np.array([0.2, 0.8])}
        for similarity, expected in [(0.0, 0.0), (0.5, 0.5), (0.9, 1.0)]:
            vector = 4 * np.array([similarity, np.sqrt(1 - similarity**2)])
            with patch("total_head.direct.profile_fit.pool", return_value=vector):
                score, gain = confidence(None, net)
                self.assertAlmostEqual(score, similarity)
                self.assertAlmostEqual(gain, expected)
        net["limits"] = np.array([0.8, 0.2])
        with (
            patch("total_head.direct.profile_fit.pool", return_value=np.ones(2)),
            self.assertRaises(ValueError),
        ):
            confidence(None, net)

    def test_contour_model_cannot_mix_folds(self):
        from total_head.direct.contour import build

        with self.assertRaisesRegex(ValueError, "training fold"):
            build(None, {"credits": np.array("A")}, None, {"credits": np.array("B")})

    def test_contour_predictions_stay_in_training_ranges(self):
        from total_head.direct.contour import predict

        x = np.arange(2048 * 24 * 24, dtype=np.float32)
        net = {
            "matrix": np.zeros((32768, 14)),
            "bias": np.arange(14),
            "low": np.full(14, 3.0),
            "high": np.full(14, 10.0),
        }
        np.testing.assert_array_equal(predict(x, net), np.clip(np.arange(14), 3, 10))

    def test_contour_smooth_blend_has_flat_ends(self):
        from total_head.direct.contour import smooth

        x = np.linspace(-0.5, 1.5, 1001)
        y = smooth(x)
        self.assertTrue((np.diff(y) >= 0).all())
        np.testing.assert_array_equal(y[x <= 0], 0.0)
        np.testing.assert_array_equal(y[x >= 1], 1.0)
        np.testing.assert_allclose(y + y[::-1], 1.0)

    def test_oral_interval_matches_scalar_extrema(self):
        from itertools import product
        from unittest.mock import patch

        from total_head.direct.oral_bound import residual

        # Abstract scalar control channels. The projection is supplied here,
        # without constructing geometry or invoking face-normal estimation.
        rng = np.random.default_rng(972)
        mid = rng.normal(size=(32, 2, 3, 1))
        mid[:, 0] += np.arange(32)[:, None, None] * 0.27
        change = rng.normal(size=(32, 3, 2, 3, 1)) * 0.3
        signs = np.array(list(product((-1, 1), repeat=3)))
        states = mid[:, None] + np.einsum("sk,bkijc->bsijc", signs, change)
        gaps = states[:, :, 0, :, None, 0] - states[:, :, 1, None, :, 0]
        expected = (gaps.min((1, 2, 3)) <= 0.01) & (gaps.max((1, 2, 3)) >= -0.01)
        self.assertTrue(expected.any() and not expected.all())
        projection = np.zeros((32, 1, 3))
        projection[..., 0] = 1
        with patch("total_head.direct.oral_bound.axes", return_value=projection):
            pred = residual(
                mid * projection[:, None], change * projection[:, None, None], 0.01
            )
            np.testing.assert_array_equal(expected, pred)
            common = rng.normal(size=(32, 3, 1, 1, 1))
            pred2 = residual(
                mid * projection[:, None],
                (change + common) * projection[:, None, None],
                0.01,
            )
            np.testing.assert_array_equal(pred, pred2)

    def test_oral_rejects_repeated_application(self):
        from total_head.direct.oral import assemble

        with self.assertRaisesRegex(ValueError, "layered ocular rig"):
            assemble(None, None, {"oral": {}, "ocular": {}})

    def test_brow_coordinates_keep_eye_offset_out_of_width(self):
        from total_head.direct.brow import denormalize, normalize

        a = np.linspace(0.025, 0.45, 64).reshape(2, 32)
        scaled = normalize(a, 0.11, 0.8)
        np.testing.assert_allclose(scaled[:, 17:], a[:, 17:] / 0.8)
        np.testing.assert_allclose(scaled[:, 2:17], (a[:, 2:17] - 0.11) / 0.8)
        np.testing.assert_allclose(denormalize(scaled, 0.11, 0.8), a)

    def test_brow_local_gate(self):
        from total_head.direct.brow import combine, local_height

        neutral = np.zeros((96, 96))
        self.assertIsNone(local_height(neutral, neutral, 0.3))
        x = np.linspace(0.025, 0.54, 64).reshape(2, 32)
        np.testing.assert_allclose(combine(x, x[::-1], 0.4, 1.0), x[::-1])
        with self.assertRaisesRegex(ValueError, "estimate"):
            combine(x, np.full_like(x, np.nan), 0.4, 0.5)

    def test_brow_requires_sagittal_controls(self):
        from total_head.direct.brow import refine

        for meta in ({}, {"sagittal": {}, "brow": {}}):
            with self.assertRaisesRegex(ValueError, "sagittal rig"):
                refine(meta, None, None, None, None)

    def test_depth_reference_is_one_translation_for_all_angles(self):
        from total_head.direct.sagittal import centered

        values = np.arange(18, dtype=float).reshape(6, 3) / 8
        y = centered(values)
        self.assertAlmostEqual(y[:, 0].mean(), 0.0)
        np.testing.assert_allclose(centered(values + 1.25), y)
        np.testing.assert_allclose(np.diff(values, axis=1), np.diff(y, axis=1))

    def test_depth_fit_requires_fresh_orbital_rig(self):
        from total_head.direct.sagittal import refine

        for meta in ({}, {"orbital": {}, "sagittal": {}}):
            with self.assertRaisesRegex(ValueError, "orbital rig"):
                refine(meta, None, None, None, None)

    def test_orbital_spacing_and_width_are_independent(self):
        from total_head.direct.orbital import parameters

        cur = np.array([0.3, -0.1, 0.5, 0.4, 0.0])
        aperture = {"regression_weight": 1.0, "goal": [0.5, 0.4, 0.0]}
        # Move the centre medially while retaining the same absolute size.
        change = parameters(cur, 0.75, aperture, np.array([0.36, 0.2, 0.16]))
        np.testing.assert_allclose(change, [-0.03, 0.0, 0.0, 0.0], atol=1e-12)
        aperture["regression_weight"] = 0.0
        np.testing.assert_allclose(
            parameters(cur, 0.75, aperture, np.array([0.45, 0.23, 0.13])),
            0.0,
            atol=1e-12,
        )

    def test_orbital_limits_and_invalid_inputs(self):
        from total_head.direct.orbital import parameters

        cur = np.array([0.3, 0.05, 0.5, 0.4, -0.025])
        aperture = {"regression_weight": 1.0, "goal": [0.45, 0.42, 0.05]}
        for values in ([0.0, 0.34, 0.25], [0.4, 0.2, np.nan], [0.4, 0.5]):
            with self.assertRaisesRegex(ValueError, "Invalid eye frame"):
                parameters(cur, 0.8, aperture, np.array(values))
        np.testing.assert_allclose(
            parameters(cur, 1.0, aperture, np.array([0.10, 0.36, 0.32])),
            [-0.126, 0.18, 0.42, 0.0945],
            atol=1e-12,
        )

    def test_canthus_depth_limit(self):
        from total_head.direct.canthus import solve

        x = np.array([0.015, 0.01, 0.02])
        rows = np.array([[1.0, 1.0, 0.0], [0, 0, 1.0]])
        limit = np.array([0.019, 0.1])
        np.testing.assert_allclose(solve(rows, limit, x), [0.012, 0.007, 0.02])
        np.testing.assert_allclose(solve(rows[:0], limit[:0], x), x)
        with self.assertRaisesRegex(ValueError, "depth bound"):
            solve(np.zeros_like(rows), -limit, x)

    def test_canthus_requires_unmodified_aperture(self):
        from total_head.direct.canthus import seal

        for meta in ({}, {"aperture": {}, "canthus": {}}):
            with self.assertRaisesRegex(ValueError, "aperture rig"):
                seal(meta, None, None)

    def test_ragged_offsets(self):
        a = [("Skin", 17, 15), ("Eye.L", 11, 9)]
        b = [("Skin", 20, 16), ("Brow.R", 36, 0), ("Eye.L", 6, 5)]
        caps = capacity([{"parts": a}, {"parts": b}])
        vi, fi = indices(caps, b)
        np.testing.assert_array_equal(vi, np.r_[0:20, 31:67, 20:26])
        np.testing.assert_array_equal(fi, np.r_[0:16, 16:21])
        with self.assertRaises(ValueError):
            indices(caps, [("Skin", 21, 12)])
        with self.assertRaises(ValueError):
            capacity([{"parts": [("Skin", 65536, 4)]}])


if __name__ == "__main__":
    unittest.main()
