"""Measure world-space errors only on corresponding chains, in the original rig."""

import json
from hashlib import sha256
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation
from total_motion import UE5_SOMA30


def check(path):
    captured = json.loads(Path(path).read_bytes())
    raw = UE5_SOMA30.read_bytes()
    if captured.get("profile_sha256") != sha256(raw).hexdigest():
        raise ValueError("correspondence profile mismatch")
    results = captured["runs"]
    profile = json.loads(raw)
    pairs = [(source, target) for target, source, _ in profile["joints"] if source]

    if len(pairs) != 23:
        raise ValueError("expected the 23 paired joints")

    def poses(row, side):
        names = row["names"]
        data = np.asarray(row["poses"], dtype=float)
        count = [54, 77][side]
        if len(names) != count or len(set(names)) != count or data.shape != (33, count, 7):
            raise ValueError("wrong skeleton or sample count")
        if not np.isfinite(data).all() or not np.allclose(np.linalg.norm(data[..., 3:], axis=2), 1, atol=1e-5):
            raise ValueError("invalid component poses")
        return data[:, [names.index(pair[side]) for pair in pairs]]

    output = []
    for side in (0, 1):
        rows = results[str(side)]
        if len({r["path"] for r in rows}) != 3 or rows[0]["names"] != rows[2]["names"]:
            raise ValueError("missing distinct retargeted assets")
        start, forward, back = [poses(row, i) for row, i in zip(rows, (side, 1-side, side), strict=True)]
        def changes(poses):
            rot = Rotation.from_quat(poses[..., 3:].reshape(-1, 4)).as_matrix().reshape(33, len(pairs), 3, 3)
            return rot @ rot[0].transpose(0, 2, 1)

        delta = changes(start) @ changes(forward).transpose(0, 1, 3, 2)
        degrees = np.degrees(Rotation.from_matrix(delta.reshape(-1, 3, 3)).magnitude())
        if degrees.max() > 0.1:
            raise ValueError("source and forward rotation changes disagree")
        soma_names = [key for _, key in pairs]
        hip = soma_names.index("Hips")
        spans = {}
        correlations = {}
        for name in ("Hips", "LeftFoot", "RightFoot", "LeftHand", "RightHand"):
            k = soma_names.index(name)
            spans[name] = float(np.linalg.norm(np.ptp(forward[:, k, :3], axis=0)))
            if spans[name] < (1 if name == "Hips" else 10):
                raise ValueError(f"lost walking motion: {name}")
            if k == hip:
                continue
            other = soma_names.index(name.replace("Left", "Right") if name.startswith("Left")
                                     else name.replace("Right", "Left"))
            relative = start[:, k, :3] - start[:, hip, :3]
            axis = np.argmax(np.ptp(relative, axis=0))
            samples = [relative[:, axis], forward[:, k, axis] - forward[:, hip, axis],
                       forward[:, other, axis] - forward[:, hip, axis]]
            if min(np.std(row) for row in samples) < 1e-5:
                raise ValueError("static relative movement")
            same, mirrored = np.corrcoef(samples)[0, 1:]
            if not (same >= 0.99 and same > mirrored):
                raise ValueError(f"wrong side or timing: {name}")
            correlations[name] = float(same)
        distance = np.linalg.norm(start[..., :3] - back[..., :3], axis=2) * 10
        initial = Rotation.from_quat(start[..., 3:].reshape(-1, 4))
        final = Rotation.from_quat(back[..., 3:].reshape(-1, 4))
        angle = np.degrees((initial.inv() * final).magnitude())
        if distance.max() > 10 or angle.max() > 1:
            raise ValueError("roundtrip exceeds 10 mm or 1 degree")
        output.append({"paired": len(pairs), "max_mm": float(distance.max()),
                       "max_deg": float(angle.max()), "forward_span_cm": spans,
                       "forward_change_error_deg": float(degrees.max()), "forward_correlation": correlations})
    return output


if __name__ == "__main__":
    import sys

    print(json.dumps(check(sys.argv[1]), indent=2))
