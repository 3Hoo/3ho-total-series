"""CPU-only intent -> constrained ambient deformation -> subdivision and inverse cage."""

import argparse
import hashlib
import tempfile
from pathlib import Path

import numpy as np
from scipy import sparse as sp
from scipy.interpolate import RBFInterpolator
from scipy.ndimage import map_coordinates
from scipy.sparse.linalg import splu
from scipy.spatial import cKDTree

from total_head import contracts as c
from total_head.assembly import masters


def project(x, camera):
    pose = np.array(camera["camera_to_canonical"])
    projection = np.array(camera["projection_gl"])
    cam = (x - pose[:3, 3]) @ pose[:3, :3]
    clip = cam @ projection[:, :3].T + projection[:, 3]
    if not np.isfinite(clip).all() or np.any(clip[:, 3] <= 0):
        raise ValueError("Invalid camera or points behind projection plane")
    ndc = clip[:, :2] / clip[:, 3:4]
    size = np.array([camera["width_px"], camera["height_px"]])
    return (ndc * [0.5, -0.5] + 0.5) * size, -cam[:, 2]


def sample(image, px):
    return map_coordinates(
        np.asarray(image, np.float32), (px[:, 1] - 0.5, px[:, 0] - 0.5), order=1, mode="constant"
    )


def visibility(intent, px, slots):
    masks = intent["masks"]
    valid = intent["mask_valid"]
    h, w = masks.shape[1:]
    inside = ((px >= 0.5) & (px <= [w - 0.5, h - 0.5])).all(1)
    weight = inside.astype(float)
    if valid[5]:
        weight *= 1 - sample(masks[5], px)
    for slot in range(5):
        if valid[slot]:
            ids = slots == slot
            weight[ids] *= sample(masks[slot], px[ids])
    return weight


def vertex_slots(a):
    slots = np.full(len(a["V0"]), -1, int)
    for slot in range(5):
        f = a["faces"][a["face_slot"] == slot]
        ids = np.unique(f[f >= 0])
        if np.any(slots[ids] != -1):
            raise ValueError("Master has shared IDs across slots")
        slots[ids] = slot
    if np.any(slots < 0):
        raise ValueError("Unowned master vertex")
    return slots


def landmarks(v, slots, loops):
    def pick(ids, k, absolute=True, reverse=False):
        x = v[ids, 0]
        order = np.argsort(abs(x) if absolute else x, kind="stable")
        if reverse:
            order = order[::-1]
        return ids[order[np.rint(np.linspace(0, len(order) - 1, k)).astype(int)]]

    arcs = [pick(loops[key], 9) for key in ("upper_lid_l", "lower_lid_l", "upper_lid_r", "lower_lid_r")]
    z = v[np.concatenate(arcs), 2].max() + 0.02
    for side in (1, -1):
        ids = np.flatnonzero((slots == 3) & (v[:, 2] > z) & (v[:, 0] * side > 0.02))
        arcs.append(pick(ids, 5))
    arcs.extend([pick(loops["upper_lip"], 6, False), pick(loops["lower_lip"], 6, False, True)])
    return np.concatenate(arcs)


def observations(v, slots, loops, intent, camera):
    ids = landmarks(v, slots, loops)
    lm = intent["lm_xyz"].astype(float)
    px = intent["lm_px"].astype(float)
    conf = float(camera["confidence"])
    if not 0 <= conf <= 1:
        raise ValueError("Bad camera confidence")
    projected, _ = project(lm, camera)
    # One reprojection step in the tangent plane; weak-perspective projection is affine.
    pose = np.array(camera["camera_to_canonical"])
    jac = (
        np.diag([camera["width_px"] / 2, -camera["height_px"] / 2])
        @ np.array(camera["projection_gl"])[:2, :3]
        @ pose[:3, :3].T
    )
    lm += conf * ((px - projected) @ np.linalg.pinv(jac).T)
    visible = visibility(intent, px, slots[ids])
    # A lid can fall on either the skin or eye side of the mask contour.
    other = slots[ids].copy()
    other[:18], other[18:36] = 1, 2
    other[46:] = 4
    visible = np.maximum(visible, visibility(intent, px, other))
    residual = lm - v[ids]
    discrepancy = np.linalg.norm(residual - intent["dv"][ids], axis=1)
    lw = intent["lm_conf"] * visible / (1 + (discrepancy / 0.22) ** 2)
    pred = v + intent["dv"]
    pred_px, _ = project(pred, camera)
    vw = intent["v_conf"] * visibility(intent, pred_px, slots)
    # Back-facing skin may use a 3D prior but never trust image evidence under occlusion.
    if intent["mask_valid"][5]:
        clear = 1 - sample(intent["masks"][5], pred_px)
    else:
        clear = 1.0
    optical_axis = np.array(camera["camera_to_canonical"])[:3, 2]
    posterior = (slots == 0) & ((v @ optical_axis) < 0)
    interior = np.isin(slots, [1, 2, 4])
    vw = np.maximum(vw, intent["v_conf"] * (0.3 * posterior + 0.75 * interior) * clear)
    return ids, residual, lw, vw


def spline(x, step=0.36):
    # A continuous cubic field drives all slots and all displaced states, not separate nearest-surface wraps.
    q = x / step
    lower = np.floor(q).astype(int)
    t = q - lower
    w = np.stack([(1 - t) ** 3, 4 - 6 * t * t + 3 * t**3, 1 + 3 * t + 3 * t * t - 3 * t**3, t**3], axis=2) / 6
    offsets = np.indices((4, 4, 4)).reshape(3, -1)
    grid = lower[:, :, None] + offsets[None] + 4
    if grid.min() < 0 or grid.max() >= 12:
        raise ValueError("Master outside supported canonical lattice")
    idx = (grid[:, 0] * 12 + grid[:, 1]) * 12 + grid[:, 2]
    weights = w[:, 0, offsets[0]] * w[:, 1, offsets[1]] * w[:, 2, offsets[2]]
    return sp.csr_matrix((weights.ravel(), idx.ravel(), np.arange(len(x) + 1) * 64), shape=(len(x), 12**3))


def graph(faces, n):
    end = np.roll(faces, -1, axis=1)
    tri = faces[:, 3] < 0
    end[tri, 2] = faces[tri, 0]
    mask = faces >= 0
    edges = np.unique(np.sort(np.stack([faces[mask], end[mask]], axis=1), axis=1), axis=0)
    incidence = sp.csr_matrix(
        (np.tile([1.0, -1.0], len(edges)), edges.ravel(), np.arange(len(edges) + 1) * 2),
        shape=(len(edges), n),
    )
    lap = incidence.T @ incidence
    lap = sp.diags(1 / lap.diagonal()) @ lap
    tris = np.concatenate([faces[:, :3], faces[~tri][:, [0, 2, 3]]])
    return incidence, lap, edges, tris


def rotations(edge0, edge1, edges, n):
    cov = np.zeros((n, 3, 3))
    prod = edge1[:, :, None] * edge0[:, None, :]
    for i in edges.T:
        np.add.at(cov, i, prod)
    u, _, vt = np.linalg.svd(cov)
    u[:, :, 2] *= np.sign(np.linalg.det(u @ vt))[:, None]
    return u @ vt


def tps(v, ids, offset, weights, dv, vw, neck):
    # Collapse repeated endpoint observations before solving the regularized thin-plate system.
    anchors = np.unique(np.r_[ids, neck, np.flatnonzero(vw > 0.05)[::24]])
    w = vw.copy()
    sums = dv * w[:, None]
    np.add.at(sums, ids, offset * weights[:, None] * 5)
    np.add.at(w, ids, weights * 5)
    w[neck], sums[neck] = 1, 0
    anchors = anchors[w[anchors] > 1e-5]
    if len(anchors) < 5 or not np.any(sums[anchors]):
        return np.zeros_like(v)
    return RBFInterpolator(
        v[anchors], sums[anchors] / w[anchors, None], kernel="thin_plate_spline", smoothing=0.025 / w[anchors]
    )(v)


def cross_vectors(v, tri):
    p = v[tri]
    return np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])


def contacts(v, slots):
    # Guard nearby layer pairs by signed separation along their rest vector. No projected vertex targets.
    pairs = cKDTree(v).query_pairs(0.045, output_type="ndarray")
    return pairs[slots[pairs[:, 0]] != slots[pairs[:, 1]]]


def safe_fraction(start, end, tri, pairs):
    normal = cross_vectors(start, tri)
    area2 = np.sum(normal * normal, axis=1)
    i, j = pairs.T
    sep = start[i] - start[j]
    sq = np.sum(sep * sep, axis=1)
    for step in (1.0, 0.875, 0.75, 0.625, 0.5, 0.25, 0.125, 0.0625, 0.03125):
        trial = start + step * (end - start)
        if not np.isfinite(trial).all():
            continue
        if np.any(np.sum(normal * cross_vectors(trial, tri), axis=1) < 0.2 * area2):
            continue
        if np.any(np.sum(sep * (trial[i] - trial[j]), axis=1) < 0.35 * sq):
            continue
        return step
    return 0.0


def fit_field(v, slots, loops, intent, camera, faces):
    ids, offset, lw, vw = observations(v, slots, loops, intent, camera)
    neck = loops["neck"]
    prior = tps(v, ids, offset, lw, intent["dv"], vw, neck)
    B = spline(v)
    incidence, lap, edges, tri = graph(faces, len(v))
    pairs = contacts(v, slots)
    diff = incidence @ B
    edge0 = incidence @ v
    # Equality constraints on every neck vertex, including shared ring endpoints.
    pin = B[neck]
    rigid = 2.5
    smooth = lap @ B
    # Penalize differential motion of each articulated insert relative to its best rigid frame.
    inserts = [np.flatnonzero(slots == i) for i in (1, 2, 4)]
    attachment = np.where(slots == 4, 3.0, np.where((slots == 1) | (slots == 2), 1.0, 0.0))
    mass = vw + 0.026 + attachment
    mat = B.T @ sp.diags(mass) @ B + rigid * (diff.T @ diff) + 6 * (smooth.T @ smooth)
    mat += B[ids].T @ sp.diags(5 * lw) @ B[ids] + 0.006 * sp.eye(B.shape[1])
    rhs = B.T @ (vw[:, None] * intent["dv"] + 0.026 * prior) + B[ids].T @ ((5 * lw)[:, None] * offset)
    system = splu(sp.bmat([[mat, pin.T], [pin, None]], format="csc"))

    def solve(b):
        return system.solve(np.vstack([b, np.zeros((len(neck), 3))]))[: B.shape[1]]

    R = rotations(edge0, incidence @ (v + prior), edges, len(v))
    coef = np.zeros((B.shape[1], 3))
    history = []
    for _ in range(5):
        target = np.einsum("nij,nj->ni", 0.5 * (R[edges[:, 0]] + R[edges[:, 1]]), edge0)
        current = v + B @ coef
        carry = np.zeros_like(v)
        for group in inserts:
            src = v[group] - v[group].mean(0)
            dst = current[group] - current[group].mean(0)
            u, _, vt = np.linalg.svd(src.T @ dst)
            u[:, -1] *= np.sign(np.linalg.det(u @ vt))
            carry[group] = src @ (u @ vt) + current[group].mean(0) - v[group]
        updated = solve(rhs + rigid * diff.T @ (target - edge0) + B.T @ (attachment[:, None] * carry))
        step = safe_fraction(v, v + B @ updated, tri, pairs)
        history.append(step)
        if step == 0:
            break
        coef = updated * step
        R = rotations(edge0, incidence @ (v + B @ coef), edges, len(v))
    return coef, {
        "iteration_steps": history,
        "active_landmarks": int((lw > 0).sum()),
        "active_vertices": int((vw > 0).sum()),
        "layer_pairs": len(pairs),
        "tps_rms": float(np.sqrt(np.mean(prior**2))),
    }


def subdivision(faces, slots, n, level=2):
    """Shared dyadic samples: bilinear on quads, barycentric on triangles, one owner per sample."""
    k = 2**level
    data, indices, indptr = [], [], [0]
    lookup = {}
    parent, uv, tri, labels = [], [], [], []
    for fi, row in enumerate(faces):
        quad = row[-1] >= 0
        local = {}
        for y in range(k + 1):
            for x in range(k + 1 if quad else k + 1 - y):
                weights = (
                    ((k - x) * (k - y), x * (k - y), x * y, (k - x) * y)
                    if quad
                    else ((k - x - y) * k, x * k, y * k, 0)
                )
                key = tuple(sorted((int(i), w) for i, w in zip(row, weights) if w))
                if key not in lookup:
                    lookup[key] = len(parent)
                    parent.append(fi)
                    uv.append((x / k, y / k))
                    for i, w in key:
                        indices.append(i)
                        data.append(w / (k * k))
                    indptr.append(len(data))
                local[x, y] = lookup[key]
        for y in range(k):
            for x in range(k if quad else k - y):
                a, b, d = local[x, y], local[x + 1, y], local[x, y + 1]
                tri.append((a, b, d))
                labels.append(slots[fi])
                if (x + 1, y + 1) in local:
                    tri.append((b, local[x + 1, y + 1], d))
                    labels.append(slots[fi])
    S = sp.csr_matrix((data, indices, indptr), shape=(len(parent), n))
    return S, {
        "parent_face": np.asarray(parent, np.int32),
        "parent_uv": np.asarray(uv, np.float32),
        "tri": np.asarray(tri, np.int32),
        "slot": np.asarray(labels, np.uint8),
    }


def depth_detail(high, sculpt, slots, intent, camera):
    delta = np.zeros_like(high)
    if "depth" not in intent:
        return delta
    tri = sculpt["tri"]
    normals = np.zeros_like(high)
    fn = cross_vectors(high, tri)
    for ids in tri.T:
        np.add.at(normals, ids, fn)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    px, z = project(high, camera)
    observed = np.stack([sample(ch, px) for ch in intent["normal"].transpose(2, 0, 1)], axis=1)
    depth = sample(intent["depth"], px)
    valid = sample(intent.get("depth_valid", intent.get("valid")), px) > 0.999
    w = visibility(intent, px, slots)
    dot = normals @ np.array(camera["camera_to_canonical"])[:3, 2]
    valid &= (
        (slots == 0)
        & (dot > 0.35)
        & (np.sum(observed * normals, axis=1) > 0.7)
        & (abs(depth - z) < 0.045)
        & (w > 0.5)
    )
    # One front sample per ray; never update the back of an occluder from the front depth map.
    pix = np.floor(px).astype(int)
    _, idx = np.unique(pix[np.argsort(z)], axis=0, return_index=True)
    visible = np.zeros(len(z), bool)
    visible[np.argsort(z)[idx]] = True
    valid &= visible
    shift = np.clip((z[valid] - depth[valid]) / dot[valid], -0.004, 0.004)
    delta[valid] = normals[valid] * (shift * w[valid] * camera["confidence"])[:, None]
    return delta


def assemble(a, loops, intent, camera):
    v = a["V0"].astype(float)
    slots = vertex_slots(a)
    coef, stats = fit_field(v, slots, loops, intent, camera, a["faces"])
    B = spline(v)
    fitted = v + B @ coef
    S, sculpt = subdivision(a["faces"], a["face_slot"], len(v))
    high = S @ fitted
    hs = a["face_slot"][sculpt["parent_face"]]
    detail = depth_detail(high, sculpt, hs, intent, camera)
    detail_step = 1.0
    cage_v = fitted
    _, lap, _, tri = graph(a["faces"], len(v))
    if np.any(detail):
        detail_step = safe_fraction(high, high + detail, sculpt["tri"], contacts(high, hs))
        detail *= detail_step
    # Back-project only the supported low frequencies. The residual stays on the sculpt.
    # With zero detail the exact inverse of S @ fitted is fitted, including the socket constraints.
    correction = np.zeros_like(fitted)
    if np.any(detail):
        rhs = S.T @ detail
        inverse = (S.T @ S + 4 * (lap.T @ lap)).tocsc()
        correction = splu(inverse).solve(rhs)
    correction[loops["neck"]] = 0
    step = safe_fraction(v, fitted + correction, tri, contacts(v, slots))
    if step == 1:
        cage_v = fitted + correction
    else:
        correction[:] = 0
    sculpt["V"] = (high + detail).astype(np.float32)
    deltas = []
    for k, base in enumerate(a["delta0"]):
        posed = v + base
        # Finite transport integrates the local frame change along the entire source motion.
        transported = base + (spline(posed) - B) @ coef
        if intent["expr_valid"][k]:
            residual = intent["expr_res"][k]
            limit = 0.1 * np.linalg.norm(base, axis=1, keepdims=True)
            transported += residual * np.minimum(
                1, limit / np.maximum(1e-12, np.linalg.norm(residual, axis=1, keepdims=True))
            )
        deltas.append(transported)
    # Bound the warp by the weakest valid state, not just the rest pose.
    from tools.eval_stage1 import pose_set

    deltas = np.asarray(deltas)
    safe = 1.0
    checked = 0
    for _, values in pose_set():
        posed = v + sum(a["delta0"][i] * amount for i, amount in values.items())
        target = cage_v + sum(deltas[i] * amount for i, amount in values.items())
        safe = min(safe, safe_fraction(posed, target, tri, contacts(posed, slots)))
        checked += 1
    stats["guarded_poses"] = checked
    if safe < 1:
        cage_v = v + safe * (cage_v - v)
        deltas = a["delta0"] + safe * (deltas - a["delta0"])
        sculpt["V"] = (S @ v + safe * (high + detail - S @ v)).astype(np.float32)
    stats["pose_step"] = safe
    stats["rollback_to_master"] = bool(not safe or not np.any(coef))
    cage = {
        "V": cage_v.astype(np.float32),
        "faces": a["faces"],
        "face_slot": a["face_slot"],
        "uv": a["uv0"],
        "delta": np.array(deltas, np.float32),
        "weight": a["weight"],
        "bone_id": a["bone_id"],
    }
    stats.update(
        detail_step=detail_step,
        detail_samples=int(np.count_nonzero(np.linalg.norm(detail, axis=1))),
        inverse_update_max=float(abs(correction).max()),
        sculpt_vertices=len(high),
        sculpt_triangles=len(sculpt["tri"]),
        neck_max_error=float(abs(cage_v[loops["neck"]] - v[loops["neck"]]).max()),
        max_displacement=float(np.linalg.norm(cage_v - v, axis=1).max()),
    )
    return sculpt, cage, stats


def solve(master_dir, intent_dir, out_root):
    master_dir, intent_dir, out_root = map(Path, (master_dir, intent_dir, out_root))
    catalog, a, loops = masters.load_approved(master_dir)
    meta = masters.read_json(intent_dir / "intent.json")
    payload = intent_dir / "intent.npz"
    if c.sha256_file(payload) != meta["payload_sha256"]:
        raise ValueError("Intent payload hash mismatch")
    intent = c.load_npz_strict(payload)
    c.validate_intent_bundle(meta, intent, len(a["V0"]), catalog["topology_sha256"])
    if meta["scale_source"] == "uncalibrated" and (
        meta["scale_m"] is not None or meta["center_m"] is not None
    ):
        raise ValueError("Uncalibrated transform must be null")
    if meta["master_id"] != catalog["master_id"] or meta["archetype"] != catalog["archetype"]:
        raise ValueError("Intent requires a different master")
    if (
        int(intent["route_p"].argmax()) != c.ARCHETYPE_TO_ID[catalog["archetype"]]
        or meta["status"] == "rejected"
    ):
        raise ValueError("Unsupported route or rejected input")
    for key in ("lm_conf", "v_conf", "route_p", "masks", "mask_valid", "expr_valid"):
        if np.min(intent[key]) < 0 or np.max(intent[key]) > 1:
            raise ValueError(f"Out of range {key}")
    bindings = masters.read_json(master_dir / "bindings.json")
    if c.sha256_file(master_dir / "bindings.json") != catalog["bindings_sha256"]:
        raise ValueError("Invalid bindings hash")
    bindings.update(
        scale_m=meta["scale_m"],
        center_m=meta["center_m"],
        scale_source=meta["scale_source"],
        engine_status="pending",
        sample_id=meta["sample_id"],
        master_id=catalog["master_id"],
    )
    for sock in bindings["sockets"]:
        if meta["scale_source"] == "uncalibrated":
            sock.update(local_to_owner_m=None, tolerance_m=None)
        elif sock["socket_id"] == "neck":
            scale = meta["scale_m"]
            if scale is None or not np.isfinite(scale) or scale <= 0 or np.shape(meta["center_m"]) != (3,):
                raise ValueError("Invalid measured transform")
            transform = np.array(sock["local_to_owner_m"], float)
            transform[:3, 3] = a["V0"][loops["neck"]].mean(0) * scale + meta["center_m"]
            sock["local_to_owner_m"] = transform.tolist()
    source = [
        master_dir / "catalog.json",
        intent_dir / "intent.json",
        Path(__file__),
        Path(masters.__file__),
        Path(c.__file__),
        masters.ROOT / "tools/eval_stage1.py",
    ]
    key = hashlib.sha256("".join(c.sha256_file(p) for p in source).encode()).hexdigest()
    final = out_root / key
    out_root.mkdir(parents=True, exist_ok=True)
    if not final.exists():
        sculpt, cage, stats = assemble(a, loops, intent, meta["camera"])
        c.validate_assembly_bundle(sculpt, cage, bindings, catalog["topology_sha256"])
        with tempfile.TemporaryDirectory(dir=out_root) as tmp:
            packet = Path(tmp) / "assembly"
            packet.mkdir()
            c.atomic_save_npz(packet / "sculpt.npz", sculpt)
            c.atomic_save_npz(packet / "cage.npz", cage)
            c.atomic_write_json(packet / "bindings.json", bindings)
            stats.update(
                sample_id=meta["sample_id"],
                input_sha256=key,
                payload_sha256=meta["payload_sha256"],
                topology_sha256=catalog["topology_sha256"],
                hashes={p.name: c.sha256_file(p) for p in packet.iterdir()},
            )
            c.atomic_write_json(packet / "solve.json", stats)
            packet.rename(final)
    stats = masters.read_json(final / "solve.json")
    for file in ("cage.npz", "sculpt.npz", "bindings.json"):
        if c.sha256_file(final / file) != stats["hashes"][file]:
            raise ValueError(f"Corrupt assembly packet: {file}")
    return final


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--master", type=Path, default=masters.ROOT / "runs/masters_v1/mint_v1")
    parser.add_argument("--intent", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    opts = parser.parse_args()
    print(solve(opts.master, opts.intent, opts.out))
