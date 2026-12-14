"""Bounded, transactional corrections of a frozen assembly. Image evidence is not a 3D oracle."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np

LIMIT = 2
ZERO = (
    "nonmanifold_edges",
    "FC_vertices",
    "FD_max_cracked_seams",
    "new_uv_flips",
    "new_zero_uv",
    "boundary_drift",
    "new_seams",
    "lost_seams",
    "gaze_skin_lash_drag",
)
CLEAN = ("occluded_pixels_used", "out_of_palette_texels")
REGIONS = ("silhouette", "cheek", "jaw", "lid_l", "lid_r")


def gate_errors(result):
    bad = []
    if result["status"] != "pass":
        bad.append("export")
    if any(value is not None and not np.isfinite(value) for value in result["residual"].values()):
        bad.append("nonfinite residual")
    for kind in ("blend", "glb"):
        row = result["roundtrip"][kind]
        if row["status"] != "pass" or row["pose_count"] != 62 or row["arc_pose_count"] != 62:
            bad.append(kind + ":poses")
        bad.extend(kind + ":" + key for key in ZERO if row[key] != 0)
        blink = [*row["opposite_eye_leak"].values(), *row["closed_to_neutral_mean_aperture"].values()]
        if len(blink) != 4 or not np.isfinite([*blink, row["socket_max_motion"]]).all():
            bad.append(kind + ":missing blink/socket measurements")
        if max(row["opposite_eye_leak"].values(), default=np.inf) > 0.05:
            bad.append("blink")
        if row["socket_max_motion"] > 1e-6:
            bad.append("socket motion")
    if result["sdf"]["monotonic_violations"] != 0:
        bad.append("shadow reversal")
    if any(result["skin"][k] != 0 for k in CLEAN):
        bad.append("contamination")
    s = result["sockets"]
    if not np.isfinite(
        [s[k] for k in ("max_neck_mm", "socket_max_motion", "scalp_motion", "max_closed_gap_p95_over_W")]
    ).all():
        bad.append("nonfinite socket/contact measurements")
    if s["max_neck_mm"] > 1 or s["socket_max_motion"] > 1e-6 or s["poses"] != 62:
        bad.append("neck")
    if s["hair_forbidden_pairs"] or not s["scalp_anchors"] or s["scalp_motion"] > 1e-6:
        bad.append("hair interference")
    if (
        s["closed_eye_pixels_front_1024"]
        or s["reversed_faces"]
        or s["contact_violations"]
        or s["max_closed_gap_p95_over_W"] > 0.02
        or not s["jaw_monotone"]
    ):
        bad.append("facial contact")
    return bad


def regression(previous, current, region):
    reasons = gate_errors(current)
    for key in REGIONS:
        a, b = previous["residual"][key], current["residual"][key]
        if a is None:
            continue
        if b is None or not np.isfinite(b):
            reasons.append("lost:" + key)
        elif key == region and a - b < 1e-4:
            reasons.append("unimproved:" + key)
        elif b > a + 1e-6:
            reasons.append("regressed:" + key)
    if previous["residual"][region] is None:
        reasons.append("unobserved:" + region)
    for kind in ("blend", "glb"):
        for metric in ("opposite_eye_leak", "closed_to_neutral_mean_aperture"):
            old = previous["roundtrip"][kind][metric]
            new = current["roundtrip"][kind][metric]
            if any(new[k] > old[k] + 1e-6 for k in old):
                reasons.append(metric)
    if (
        current["sockets"]["max_closed_gap_p95_over_W"]
        > previous["sockets"]["max_closed_gap_p95_over_W"] + 1e-6
    ):
        reasons.append("lid gap")
    return sorted(set(reasons))


@dataclass(frozen=True)
class Candidate:
    directory: Path
    packet: Path
    report: dict


def repair(initial, propose, build):
    errors = gate_errors(initial.report)
    if errors:
        raise ValueError(f"No valid baseline: {errors}")
    good = initial
    history = []
    for step in range(1, LIMIT + 1):
        request = propose(good, history)
        if request is None:
            break
        region = request["region"]
        params = request["solver_edit"]
        allowed = {"jaw": "chin_height", "cheek": "cheek_width"}
        if (
            region not in allowed
            or set(params) != {allowed[region]}
            or not all(np.isfinite(v) and abs(v) <= 0.018 for v in params.values())
        ):
            raise ValueError("Unsafe or unbounded correction")
        entry = {"pass": step, "rubric": request, "before": good.report["residual"]}
        try:
            trial = build(good, request, step)
            if trial.packet == good.packet or trial.directory == good.directory:
                raise ValueError("Correction must use a new immutable packet")
            entry["trial"] = trial.report["residual"]
            reasons = regression(good.report, trial.report, region)
        except (RuntimeError, ValueError, KeyError, ArithmeticError) as error:
            reasons = [f"validation: {error}"]
        if not reasons:
            good = trial
        entry.update(
            action="rollback" if reasons else "accept", reasons=reasons, last_good=good.directory.name
        )
        history.append(entry)
        if reasons:
            break
    return good, history


def ordered_socket(head, body, scale):
    if head.shape != body.shape or head.shape != (16, 3) or not np.isfinite(scale) or scale <= 0:
        raise ValueError("Expected a measured pair of ordered 16-vertex rings")
    distance = np.linalg.norm(head - body, axis=1)
    if not np.isfinite(distance).all():
        raise ValueError("Invalid socket")
    return float(distance.max()), float(distance.max() * 1000 * scale)


def visible_palette(rgb, skin, masks):
    from scipy import ndimage as ndi

    pixels = rgb.astype(float)
    neutral = (np.ptp(pixels, axis=2) < 12) & (pixels.mean(2) > np.mean(skin) * 0.92)
    labels, n = ndi.label(neutral)
    eyes = []
    for index in (1, 2):
        confidence = masks[index] * (1 - masks[5])
        support = np.bincount(labels.ravel(), weights=confidence.ravel(), minlength=n + 1)
        if not n or support[1:].max() < 12:
            eyes.append(None)
            continue
        counts = np.bincount(labels.ravel())
        support[support < 0.5 * counts] = 0
        if support[1:].max() < 12:
            eyes.append(None)
            continue
        white = labels == 1 + support[1:].argmax()
        y, x = np.where(white)
        region = np.zeros_like(white)
        region[y.min() : y.max() + 1, x.min() : x.max() + 1] = True
        sclera = np.median(pixels[white], axis=0)
        local = region & (confidence > 0.4)
        distance = np.linalg.norm(pixels - sclera, axis=2)
        pigment = (
            local
            & (distance > 25)
            & (np.linalg.norm(pixels - skin, axis=2) > 23)
            & (pixels.mean(2) > sclera.mean() * 0.38)
        )
        ink = ndi.maximum_filter(white, size=13) & (pixels.mean(2) < sclera.mean() * 0.3) & (masks[5] < 0.2)
        if pigment.sum() < 6 or not ink.any():
            eyes.append(None)
            continue
        samples = pixels[pigment]
        bins = np.floor((samples + 4) / 8).astype(int) @ [1089, 33, 1]
        pigment_color = np.median(samples[bins == np.bincount(bins).argmax()], axis=0)
        eyes.append(np.array([pigment_color, sclera, np.median(pixels[ink], axis=0)]))
    inferred = [eye is None for eye in eyes]
    if all(inferred):
        raise ValueError("Neither eye provides reliable texture evidence")
    pair = np.stack([eyes[1 - i] if eye is None else eye for i, eye in enumerate(eyes)])
    return {
        "iris": pair[:, 0],
        "white": pair[:, 1].mean(0),
        "ink": pair[:, 2].mean(0),
        "oral": skin * np.array([0.55, 0.25, 0.32]),
    }, inferred


def gap_ratio(points, loops, side):
    curves = []
    for arc in ("upper", "lower"):
        curve = points[loops[f"{arc}_lid_{side}"]][:, [0, 2]]
        curves.append(curve[curve[:, 0].argsort()])
    lo = max(q[0, 0] for q in curves)
    hi = min(q[-1, 0] for q in curves)
    if hi <= lo:
        raise ValueError("Collapsed lid width")
    up, down = [np.interp(np.linspace(lo, hi, 65), *q.T) for q in curves]
    return float(np.quantile(abs(up - down), 0.95) / (hi - lo))


def grades(values, edits=None):
    rows = []
    for name, value in values.items():
        if name not in REGIONS:
            continue
        grade = "unobserved" if value is None else "A" if value <= 2 else "B" if value <= 5 else "C"
        ref = (
            "visible predicted lid aperture"
            if name.startswith("lid")
            else "unoccluded mask contour in the intent camera"
        )
        rows.append(
            {
                "region": name,
                "criterion": "absolute projected difference (px)",
                "grade": grade,
                "reference_fact": ref,
                "visible_difference": value,
                "solver_edit": (edits or {}).get(name, {}),
            }
        )
    return rows


class Evidence:
    def __init__(self, a, loops, intent, cam, inferred):
        from scipy import ndimage as ndi

        from total_head.assembly import solve
        from total_head.texture import albedo

        self.camera = cam
        self.loops = loops
        self.mask = albedo.normalized_masks(intent, (cam["height_px"], cam["width_px"]))
        self.slots = solve.vertex_slots(a)
        self.tri = solve.graph(a["faces"], len(self.slots))[3]
        self.tri = self.tri[(self.slots[self.tri[:, 0]] == 0) & (a["V0"][self.tri, 2].mean(1) > -0.74)]
        self.lids = []
        for i in range(2):
            pts = intent["lm_px"][18 * i : 18 * i + 18].reshape(2, 9, 2)
            self.lids.append(
                None if inferred[i] else float(np.mean(np.linalg.norm(pts[0, 1:-1] - pts[1, 1:-1], axis=1)))
            )
        visible = ndi.binary_fill_holes((self.mask[0] > 0.55) & (self.mask[5] < 0.25))
        self.edges = np.argwhere(
            visible & ~ndi.binary_erosion(visible) & (ndi.maximum_filter(self.mask[5], 3) < 0.45)
        )
        self.eye_y = float(np.mean(intent["lm_px"][:36, 1]))
        self.mouth_y = float(np.mean(intent["lm_px"][46:, 1]))
        self.active = None

    def measure(self, x):
        from scipy import ndimage as ndi

        from total_head.assembly import solve
        from total_head.texture import albedo

        xy, depth = solve.project(x, self.camera)
        shape = self.mask.shape[1:]
        owner, _, _ = albedo.rasterize(np.c_[xy, depth], self.tri, *shape)
        silhouette = ndi.binary_fill_holes(owner >= 0)
        contour = silhouette & ~ndi.binary_erosion(silhouette)
        distance = ndi.distance_transform_edt(~contour)
        y, xp = self.edges.T
        residual = distance[y, xp]
        if self.active is None:
            self.active = {
                "silhouette": np.ones(len(y), bool),
                "cheek": (y >= self.eye_y) & (y < self.mouth_y),
                "jaw": y >= self.mouth_y,
            }
        values = {k: float(residual[m].mean()) if m.any() else None for k, m in self.active.items()}
        for side, ref in zip(("l", "r"), self.lids, strict=True):
            upper, lower = [xy[self.loops[f"{arc}_lid_{side}"]] for arc in ("upper", "lower")]
            top, bottom = [
                q[np.rint(np.linspace(0, len(q) - 1, 9)).astype(int)[1:-1]] for q in (upper, lower)
            ]
            aperture = np.linalg.norm(top - bottom, axis=1).mean()
            values["lid_" + side] = float(abs(aperture - ref)) if ref is not None else None
        return values


def local_field(a, loops, region):
    from total_head.assembly import solve

    v = a["V0"]
    x, y, z = v.T

    def smooth(t):
        u = np.clip(t, 0, 1)
        return u * u * (3 - 2 * u)

    skin = solve.vertex_slots(a) == 0
    field = np.zeros_like(v)
    if region == "jaw":
        field[:, 2] = smooth((-0.55 - z) / 0.12) * smooth((-y - 0.22) / 0.21) * smooth((0.42 - abs(x)) / 0.16)
    elif region == "cheek":
        field[:, 0] = (
            np.sign(x)
            * smooth((abs(x) - 0.22) / 0.16)
            * smooth((-y - 0.1) / 0.24)
            * smooth((-0.24 - z) / 0.12)
            * smooth((z + 0.61) / 0.13)
        )
    else:
        raise ValueError("Protected region")
    field[~skin] = 0
    field[np.concatenate(list(loops.values()))] = 0
    return field


def choose(a, loops, x, evidence, history):
    before = evidence.measure(x)
    proposals = []
    for region, parameter in (("jaw", "chin_height"), ("cheek", "cheek_width")):
        if before[region] is None or before[region] <= 2:
            continue
        if any(item["rubric"]["region"] == region for item in history):
            continue
        field = local_field(a, loops, region)
        for amount in (-0.018, 0.018):
            score = evidence.measure(x + amount * field)
            gain = before[region] - score[region]
            safe = all(score[k] <= v + 1e-6 for k, v in before.items() if v is not None)
            proposals.append((safe and gain > 1e-4, gain, region, parameter, amount))
    if not proposals:
        return None
    _, _, region, parameter, amount = max(proposals)
    return next(row for row in grades(before, {region: {parameter: amount}}) if row["region"] == region)
