# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["numpy>=2", "scipy", "pillow", "numba", "embreex", "shapely>=2"]
# ///
"""M3 blind OOF dev replay on published CPU packets and real Mint assembly interfaces."""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import eval_rig_texture as m2
from tools import eval_stage1 as ev
from total_head import contracts as c
from total_head.assembly import masters

MASTER = m2.MASTER
OUT = ROOT / "runs/m3_final_eval"
PACKETS = ROOT / "runs/intent_v2_calibrated_anime_sheet/eval_packets"
CASES = ("vipe_1509_v0", "vipe_1525_v1", "vipe_2517_v2", "vipe_2603_v0")
HAIR = ("Hair.front", "Hair.back", "Hair.side", "Hair.sidetail", "Hair.Band")


def blender(mode, work, packet):
    entry = Path(m2.__file__) if mode in ("ai", "build") else Path(__file__)
    subprocess.run(
        [
            "blender",
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "-t",
            "2",
            "--python-exit-code",
            "1",
            "-P",
            str(entry),
            "--",
            mode,
            str(work),
            str(packet),
        ],
        check=True,
        cwd=ROOT,
        env={
            **os.environ,
            "BLENDER_USER_RESOURCES": str(OUT / "blender_user"),
            "BLENDER_USER_EXTENSIONS": str(OUT / "blender_user/extensions"),
        },
    )


def extract(work):
    import bmesh
    import bpy

    from total_head.assembly import mint

    catalog, a, loops = masters.load_approved(MASTER)
    if c.sha256_file(mint.SOURCE) != mint.SHA:
        raise ValueError("Changed assembly source")
    bpy.ops.wm.open_mainfile(filepath=str(mint.SOURCE), load_ui=False, use_scripts=False)
    objects = bpy.data.objects
    for name in ("Body", *HAIR):
        for mod in objects[name].modifiers:
            if mod.type == "NODES":
                mod.show_viewport = False
            if mod.type == "SUBSURF":
                mod.show_viewport = True
                mod.levels = 1 if name == "Body" else mod.render_levels
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()

    def mesh(name):
        obj = objects[name].evaluated_get(graph)
        xyz = np.array([obj.matrix_world @ v.co for v in obj.data.vertices])
        pos = (xyz - catalog["center_m"]) / catalog["scale_m"]
        obj.data.calc_loop_triangles()
        return obj.data, pos

    me, body = mesh("Body")
    bm = bmesh.new()
    bm.from_mesh(me)
    first = {f for e in bm.edges if e.is_boundary for f in e.link_faces}
    head = {g for f in first for e in f.edges for g in e.link_faces}
    edges = [
        tuple(v.index for v in e.verts)
        for e in bm.edges
        if len(e.link_faces) == 2 and sum(f in head for f in e.link_faces) == 1
    ]
    ring = masters.neck_ring(edges, body)
    if len(ring) != 16 or not np.allclose(body[ring], a["V0"][loops["neck"]], atol=2e-6):
        raise ValueError("Artist boundary and registered ordered neck disagree")
    removed = {f.index for f in head}
    tris = np.array([t.vertices[:] for t in me.loop_triangles if t.polygon_index not in removed], np.int32)
    bm.free()
    xyz, faces, ids, materials = [], [], [], []
    n = 0
    for i, name in enumerate(HAIR):
        me, pos = mesh(name)
        xyz.append(pos)
        faces.extend(np.array(t.vertices[:]) + n for t in me.loop_triangles)
        materials.extend(me.materials[t.material_index].name for t in me.loop_triangles)
        ids.extend([i] * len(me.loop_triangles))
        n += len(pos)
    c.atomic_save_npz(
        work / "interfaces.npz",
        {
            "body": body,
            "body_tri": tris,
            "ring": np.array(ring),
            "hair": np.vstack(xyz),
            "hair_tri": np.array(faces, np.int32),
            "hair_obj": np.array(ids),
            "materials": np.array(materials),
            "source_sha256": np.array(mint.SHA),
        },
    )


def scalp_ring(a):
    crown = int(a["V0"][:, 2].argmax())
    faces = a["faces"][np.any(a["faces"] == crown, axis=1)]
    edges = [
        (int(i), int(j))
        for row in faces
        for i, j in zip(row, np.roll(row, -1), strict=True)
        if crown not in (i, j)
    ]
    return np.array(masters.neck_ring(edges, a["V0"]))


def mounted_hair(r, offset, spread):
    hair = r["hair"].copy()
    ix = np.unique(r["hair_tri"][r["hair_obj"] == HAIR.index("Hair.side")])
    t = np.clip((0.96 - hair[ix, 2]) / 0.32, 0, 1)
    hair[ix, 0] += np.sign(hair[ix, 0]) * spread * t * t * (3 - 2 * t)
    hair[ix, 2] += 0.55 * spread * t * t * (3 - 2 * t) * np.clip((hair[ix, 2] - 0.08) / 0.4, 0, 1)
    return hair + offset


def check_sockets(work, packet):
    import bpy
    from mathutils.bvhtree import BVHTree

    from total_head.assembly import critic

    cat, a, loops = masters.load_approved(MASTER)
    cage = c.load_npz_strict(packet / "cage.npz")
    v = cage["V"]
    r = c.load_npz_strict(OUT / "interfaces.npz")
    bind = masters.read_json(work / "asset/bindings.json")
    if r["source_sha256"].item() != cat["source_sha256"]:
        raise ValueError("Socket lineage drift")
    ring, cap = (np.asarray(s["ring_order"]) for s in bind["sockets"])
    if not np.array_equal(loops["neck"], ring) or not np.array_equal(cap, scalp_ring(a)):
        raise ValueError("Socket ordering mismatch")
    body_ring = r["body"][r["ring"]]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(
        filepath=str(work / "asset/head.glb"), merge_vertices=False, disable_bone_shape=True
    )
    objects = ev.scene_objects()
    ids = ev.identity(objects, len(v))
    flat = np.concatenate(ids)
    inverse = np.unique(flat, return_index=True)[1]
    keys, _ = ev.surface(objects, ids, a, True)
    tri = keys[:, 1:]
    slots = keys[:, 0]
    rest = a["V0"][tri].mean(1)
    # Protect the entire anterior facial panel up to the hairline, including both ocular inserts and cards.
    protected = (slots != 0) | ((rest[:, 1] < -0.22) & (rest[:, 2] < 0.55))
    hair_tri = r["hair_tri"].tolist()

    def tree(x, t):
        return BVHTree.FromPolygons(x.tolist(), t, all_triangles=True)

    offset = v[cap].mean(0) - a["V0"][cap].mean(0)
    if not np.allclose(offset, bind["sockets"][1]["canonical_offset"], atol=1e-6):
        raise ValueError("Hair root registration drift")
    spread = bind["sockets"][1]["side_spread"]
    hair = mounted_hair(r, offset, spread)
    ht = tree(hair, hair_tri)
    neutral = tree(v, tri.tolist())
    original = tree(mounted_hair(r, offset, 0), hair_tri)
    initial = sum(bool(protected[j]) for _, j in original.overlap(neutral))
    anchors = ht.overlap(neutral)
    anchor_count = sum(rest[j, 2] > 0.7 for _, j in anchors)
    stats = {
        "poses": 0,
        "source_sha256": r["source_sha256"].item(),
        "body_ring": r["ring"].tolist(),
        "socket_max_motion": 0.0,
        "max_neck_mm": 0.0,
        "max_neck_canonical": 0.0,
        "scalp_motion": 0.0,
        "hair_objects": list(HAIR),
        "hair_triangles": len(hair_tri),
        "side_spread": spread,
        "protected_region": "all inserts + anterior Skin in Mint rest (centroid y < -0.22, z < 0.55)",
        "unadjusted_front_pairs": initial,
        "scalp_anchors": int(anchor_count),
        "hair_forbidden_pairs": 0,
        "hair_allowed_pairs_max": 0,
        "max_closed_gap_p95_over_W": 0.0,
        "scale_basis": "Mint master scale_m; uncalibrated portrait size is not inferred",
        "max_pairs_by_slot": {name: 0 for name in c.EXPORT_PART_SLOTS},
    }
    graph = bpy.context.evaluated_depsgraph_get()
    frames = []
    jaw = []
    for label, pose in ev.pose_set():
        controls = {name: pose.get(i, 0.0) for i, name in enumerate(c.EXPORT_CONTROL_CHANNELS)}
        for key, rule in bind["correctives"].items():
            w = controls[rule["control"]]
            controls[key] = 4 * w * (1 - w)
        for obj in objects:
            for key in obj.data.shape_keys.key_blocks[1:]:
                key.value = controls[key.name]
        bpy.context.view_layer.update()
        coords = []
        for obj in objects:
            current = obj.evaluated_get(graph)
            coords.extend(current.matrix_world @ q.co for q in current.data.vertices)
        x = np.asarray(coords)[inverse]
        frames.append(x)
        canonical, mm = critic.ordered_socket(x[ring], body_ring, cat["scale_m"])
        stats["poses"] += 1
        stats["max_neck_canonical"] = max(stats["max_neck_canonical"], canonical)
        stats["max_neck_mm"] = max(stats["max_neck_mm"], mm)
        for indices, metric in ((ring, "socket_max_motion"), (cap, "scalp_motion")):
            stats[metric] = max(stats[metric], float(np.linalg.norm(x[indices] - v[indices], axis=1).max()))
        pairs = ht.overlap(tree(x, tri.tolist()))
        hits = [j for _, j in pairs if protected[j]]
        stats["hair_forbidden_pairs"] += len(hits)
        stats["hair_allowed_pairs_max"] = max(stats["hair_allowed_pairs_max"], len(pairs) - len(hits))
        for k, name in enumerate(c.EXPORT_PART_SLOTS):
            stats["max_pairs_by_slot"][name] = max(
                stats["max_pairs_by_slot"][name], sum(int(slots[j] == k) for j in hits)
            )
        for side in ("l", "r"):
            if controls["Blink_" + side.upper()] == 1:
                gap = critic.gap_ratio(x, loops, side)
                stats["max_closed_gap_p95_over_W"] = max(stats["max_closed_gap_p95_over_W"], gap)
        if label.startswith("JawOpen:"):
            jaw.append(float(x[loops["upper_lip"][6], 2] - x[loops["lower_lip"][6], 2]))
    stats["jaw_curve"] = jaw
    stats["jaw_monotone"] = bool(np.all(np.diff(jaw) > 0))
    c.atomic_save_npz(
        work / "posed.npz",
        {
            "frames": np.array(frames, np.float32),
            "logical_tri": flat[c.load_npz_strict(work / "visual.npz")["tri"]],
            "tri": tri,
            "slots": slots,
            "hair": hair,
        },
    )
    c.atomic_write_json(work / "sockets.json", stats)


def prepare_mount(work, packet):
    from mathutils.bvhtree import BVHTree

    cat, a, _ = masters.load_approved(MASTER)
    cage = c.load_npz_strict(packet / "cage.npz")
    r = c.load_npz_strict(OUT / "interfaces.npz")
    cap = scalp_ring(a)
    offset = cage["V"][cap].mean(0) - a["V0"][cap].mean(0)
    f = cage["faces"]
    quad = f[:, 3] >= 0
    triangles = np.vstack([f[:, :3], f[quad][:, [0, 2, 3]], f[quad][:, [0, 1, 3]], f[quad][:, 1:]])
    slot = np.concatenate([cage["face_slot"]] + [cage["face_slot"][quad]] * 3)
    p = a["V0"][triangles].mean(1)
    protected = triangles[(slot != 0) | ((p[:, 1] < -0.22) & (p[:, 2] < 0.55))]
    face = BVHTree.FromPolygons(cage["V"].tolist(), protected.tolist(), all_triangles=True)
    for width in np.arange(0, 0.211, 0.015):
        hair = mounted_hair(r, offset, width)
        tree = BVHTree.FromPolygons(hair.tolist(), r["hair_tri"].tolist(), all_triangles=True)
        if not tree.overlap(face):
            break
    else:
        raise ValueError("No safe hair socket within the attachment envelope")
    c.atomic_write_json(
        work / "mount.json",
        {
            "owner": "TotalHead",
            "mate": "HairDeck",
            "socket_id": "scalp",
            "ring_order": cap.tolist(),
            "canonical_offset": offset.tolist(),
            "side_spread": float(width),
            "local_to_owner_m": None,
            "tolerance_m": None,
            "source_sha256": cat["source_sha256"],
        },
    )


def bake(work, packet, intent, image):
    from PIL import Image

    from total_head.assembly import critic
    from total_head.texture import albedo, eyes_cards, face_sdf

    meta = masters.read_json(intent / "intent.json")
    d = c.load_npz_strict(intent / "intent.npz")
    source = masters.read_json(packet / "solve.json")
    cat, _, loops = masters.load_approved(MASTER)
    if c.sha256_file(image) != meta["image_sha256"] or source["payload_sha256"] != meta["payload_sha256"]:
        raise ValueError("Wrong image or assembly payload")
    layout = c.load_npz_strict(work / "layout.npz")
    cage = c.load_npz_strict(packet / "cage.npz")
    h = c.load_npz_strict(packet / "sculpt.npz")
    bind = masters.read_json(packet / "bindings.json")
    bind["sockets"].append(masters.read_json(work / "mount.json"))
    c.validate_assembly_bundle(h, cage, bind, cat["topology_sha256"])
    asset = work / "asset"
    asset.mkdir()
    cage["uv"] = layout["uv"]
    uv = eyes_cards.bake_uv(cage, layout["labels"], layout["chart"])
    c.atomic_save_npz(work / "bake.npz", {"uv1": uv})
    rgb = np.asarray(Image.open(image).convert("RGB"))
    cam = meta["camera"]
    obs = albedo.observe(work, rgb, d, cam, h)
    pal, inferred = critic.visible_palette(rgb, obs[1], obs[-1])
    cards = eyes_cards.make_maps(asset, uv, cage["faces"], cage["face_slot"], pal)
    cards["iris_mirrored_for_missing_evidence_L_R"] = inferred
    sdf, skin = face_sdf.bake(
        asset,
        h,
        uv[cage["face_slot"] == 0],
        layout["labels"][cage["face_slot"] == 0] == "Body.Mouth",
        obs,
        rgb,
        cam,
        pal["oral"],
        [cage["V"][loops[k]] for k in ("upper_lip", "lower_lip")],
    )
    bind.update(
        appearance="unlit_npr",
        materials=list(c.EXPORT_PART_SLOTS),
        texcoord=1,
        textures={
            key: {
                "path": key + ".png",
                "colorspace": "Non-Color" if key.endswith("_Map") else "sRGB",
                "sha256": c.sha256_file(asset / (key + ".png")),
            }
            for key in m2.MAPS
        },
        parameters={
            "Base Texture": {name: name + ".png" for name in c.EXPORT_PART_SLOTS},
            "FaceSDF_Map": "FaceSDF_Map.png",
            "ILM_Mask_Map": "ILM_Mask_Map.png",
            "Curve Atlas Shadow": {
                "range_degrees": [-180, 180],
                "positive_x": "R",
                "negative_x": "G",
                "light": "smoothstep(-0.025,0.025,threshold-abs(azimuth_deg)/180)",
                "shadow_multiplier_linear": [0.62, 0.52, 0.64],
            },
        },
        ilm={"R": "toon shadow receiver", "G": "front region", "B": "oral interior and registered lip rim"},
        cutout={"Eyebrow_Eyelash": 0.5},
        bones=list(m2.rig.BONES),
        correctives={
            name: {"control": "Blink_" + name[-1], "weight": "4*w*(1-w)"} for name in m2.rig.ARC_NAMES
        },
        geometry_space="canonical",
        master_sha256=cat["master_sha256"],
    )
    c.atomic_write_json(asset / "bindings.json", bind)
    c.atomic_write_json(work / "textures.json", {"skin": skin, "cards": cards, "sdf": sdf})
    return inferred


def facial_contacts(work, packet):
    from total_head.assembly import solve
    from total_head.texture.albedo import rasterize

    cat, a, _ = masters.load_approved(MASTER)
    posed = c.load_npz_strict(work / "posed.npz")
    frames, tri = posed["frames"], posed["tri"]
    slots = solve.vertex_slots(a)
    stats = masters.read_json(work / "sockets.json")
    flips = violations = exposed = 0
    for (_, pose), actual in zip(ev.pose_set(), frames, strict=True):
        master = a["V0"] + sum(a["delta0"][k] * weight for k, weight in pose.items())
        for k, side in enumerate(("L", "R")):
            w = pose.get(k, 0)
            if 0 < w < 1:
                start, end = cat["source_spans"]["Body.Eye." + side]
                master += 4 * w * (1 - w) * m2.rig.lid_arc(a["V0"][start:end], a["delta0"][k])
        closed = [slot for slot in (1, 2) if pose.get(slot - 1, 0) == 1]
        if closed:
            screen = np.c_[
                (actual[:, 0] * 0.46 + 0.5) * 1024, (0.5 - actual[:, 2] * 0.46) * 1024, actual[:, 1]
            ]
            owner, _, _ = rasterize(screen, tri, 1024, 1024)
            exposed += int(np.isin(posed["slots"][owner[owner >= 0]], closed).sum())
        ref = solve.cross_vectors(master, tri)
        now = solve.cross_vectors(actual, tri)
        flips += int(np.sum(np.sum(ref * now, axis=1) <= 0))
        i, j = solve.contacts(master, slots).T
        sep = master[i] - master[j]
        length2 = np.sum(sep * sep, axis=1)
        violations += int(np.sum(np.sum(sep * (actual[i] - actual[j]), axis=1) < 0.35 * length2))
    stats.update(
        reversed_faces=flips,
        contact_violations=violations,
        closed_eye_pixels_front_1024=exposed,
        facial_guard="master pose oriented triangles and signed inter-slot separation at 0.35 of native rest vector",
    )
    return stats


def evaluate(work, packet, intent, image):
    from total_head.assembly import critic

    _, a, loops = masters.load_approved(MASTER)
    work.mkdir(parents=True)
    blender("prepare", work, packet)
    inferred = bake(work, packet, intent, image)
    blender("replay", work, packet)
    report = m2.audit(work, intent)
    report["sockets"] = facial_contacts(work, packet)
    evidence = critic.Evidence(
        a, loops, c.load_npz_strict(intent / "intent.npz"), report["input"]["camera"], inferred
    )
    report["residual"] = evidence.measure(c.load_npz_strict(packet / "cage.npz")["V"])
    report["rubric"] = critic.grades(report["residual"])
    report["gate_errors"] = critic.gate_errors(report)
    c.atomic_write_json(work / "audit.json", report)
    return critic.Candidate(work, packet, report)


def trial_packet(destination, original, a, loops, request):
    from total_head.assembly import critic, solve

    cage = c.load_npz_strict(original / "cage.npz")
    sculpt = c.load_npz_strict(original / "sculpt.npz")
    bind = masters.read_json(original / "bindings.json")
    field = critic.local_field(a, loops, request["region"])
    (amount,) = request["solver_edit"].values()
    shift = amount * field
    S, grid = solve.subdivision(cage["faces"], cage["face_slot"], len(shift))
    for key in ("tri", "slot", "parent_face", "parent_uv"):
        if not np.array_equal(grid[key], sculpt[key]):
            raise ValueError("Parent correspondence changed")
    for points, change, tri in (
        (cage["V"], shift, solve.graph(cage["faces"], len(shift))[3]),
        (sculpt["V"], S @ shift, sculpt["tri"]),
    ):
        before = solve.cross_vectors(points, tri)
        points += change
        after = solve.cross_vectors(points, tri)
        if np.any((before * after).sum(1) < 0.2 * (before * before).sum(1)):
            raise ValueError("Local edit folds surface")
    c.validate_assembly_bundle(sculpt, cage, bind, c.compute_topology_sha256(a["faces"], a["face_slot"]))
    destination.mkdir()
    c.atomic_save_npz(destination / "cage.npz", cage)
    c.atomic_save_npz(destination / "sculpt.npz", sculpt)
    c.atomic_write_json(destination / "bindings.json", bind)
    receipt = masters.read_json(original / "solve.json")
    hashes = {name: c.sha256_file(destination / name) for name in receipt["hashes"]}
    c.atomic_write_json(
        destination / "solve.json",
        {
            "payload_sha256": receipt["payload_sha256"],
            "parent_cage_sha256": receipt["hashes"]["cage.npz"],
            "solver_edit": request["solver_edit"],
            "hashes": hashes,
        },
    )
    return destination


def process(base, name):
    from total_head.assembly import critic, solve

    intent = PACKETS / name
    image = ROOT / "data/vipe/renders" / (name + ".png")
    _, a, loops = masters.load_approved(MASTER)
    packet = solve.solve(MASTER, intent, OUT / "assembly")
    start = evaluate(base / "base", packet, intent, image)
    info = start.report
    evidence = critic.Evidence(
        a,
        loops,
        c.load_npz_strict(intent / "intent.npz"),
        info["input"]["camera"],
        info["cards"]["iris_mirrored_for_missing_evidence_L_R"],
    )

    def propose(good, history):
        x = c.load_npz_strict(good.packet / "cage.npz")["V"]
        return critic.choose(a, loops, x, evidence, history)

    def build(good, request, step):
        path = trial_packet(base / f"packet{step}", good.packet, a, loops, request)
        try:
            return evaluate(base / f"trial{step}", path, intent, image)
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f"Blender rejected trial: {exc.returncode}") from exc

    good, history = critic.repair(start, propose, build)
    result = {
        "input": name,
        "history": history,
        "baseline": info["residual"],
        "final": good.report["residual"],
        "selected": good.directory.name,
        "cage_sha256": c.sha256_file(good.packet / "cage.npz"),
        "baseline_sha256": c.sha256_file(packet / "cage.npz"),
        "audit": good.report,
    }
    c.atomic_write_json(base / "selection.json", result)
    print(name, "selected", good.directory.name, "gates", good.report["gate_errors"], flush=True)
    return result


def split_records():
    entries = masters.read_json(ROOT / "runs/m0_lineage_audit/clean_training_manifest_v1.json")["entries"]
    train = {e["family_id"] for e in entries if e["assigned_split"] == "train"}
    records = {}
    for name in CASES:
        matches = [e for e in entries if e["id"] == name.rsplit("_v", 1)[0]]
        (row,) = matches
        if (
            row["assigned_split"] != "out_of_family_dev"
            or row["family_id"] in train
            or row["is_synthetic_warp"]
        ):
            raise ValueError("Unqualified family: " + name)
        if name not in {Path(p).stem for p in row["renders"]}:
            raise ValueError("Missing view")
        records[name] = {k: row[k] for k in ("family_id", "license", "assigned_split")}
    if len({r["family_id"] for r in records.values()}) != len(CASES):
        raise ValueError("Holdout families overlap")
    return records


def diagnostic(view, posed, ref, a, maps, mode, yaw):
    from PIL import Image, ImageDraw

    from total_head.texture.albedo import rasterize
    from total_head.texture.face_sdf import shade

    size = 640
    angle = np.deg2rad(yaw)
    cs, sn = np.cos(angle), np.sin(angle)

    def transform(v):
        x, y, z = v.T
        pos = np.stack([cs * x - sn * y, -z, sn * x + cs * y], axis=1)
        center, zoom = {"mount": (0.11, 0.306), "neck": (-0.93, 1.05), "game": (0.05, 0.132)}.get(
            mode, (0, 0.46)
        )
        pos[:, :2] = (pos[:, :2] + [0, center]) * zoom * size + size / 2
        pos[:, 2] *= zoom * size
        return pos

    combined = mode in ("mount", "neck", "game")
    v = view["neutral"]
    tri = view["tri"]
    slots = view["slot"]
    if combined:
        n = len(v)
        body = ref["body"]
        body_tri = ref["body_tri"]
        body_tri = body_tri[np.max(body[body_tri, 2], axis=1) > -1.64]
        if mode == "game":
            body_tri = body_tri[:0]
        xyz = np.vstack([v, body, posed["hair"]])
        indices = np.vstack([tri, n + body_tri, n + len(body) + ref["hair_tri"]])
    else:
        xyz = v
        indices = tri
    screen = transform(xyz)
    owner, bary, _ = rasterize(screen, indices, size, size)
    valid = owner >= 0
    fi = owner[valid]
    w = bary[valid]
    colors = np.zeros((len(fi), 3))
    points = screen[indices]
    normal = np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0])
    shading_ids = indices if combined else posed["logical_tri"]
    normals = np.zeros_like(screen)
    for j in shading_ids.T:
        np.add.at(normals, j, normal)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    light = np.clip(
        abs(np.einsum("ij,ij->i", w, (normals @ np.array([0.38, 0.45, 0.81]))[shading_ids[fi]])), 0, 1
    )
    colors[:] = np.array([204, 207, 218]) * (0.49 + 0.51 * light[:, None])
    if mode == "wire":
        faces = a["faces"]
        edges = set()
        for f in faces:
            q = f[f >= 0]
            for i, j in zip(q, np.roll(q, 1), strict=True):
                edges.add(tuple(sorted((i, j))))
        # Match the GLB draw order by corner IDs, not the sorted contact list.
        logical = posed["logical_tri"]
        edge_mask = np.array(
            [[tuple(sorted((f[j - 1], f[j - 2]))) in edges for j in range(3)] for f in logical]
        )
        xy = points[:, :, :2]
        lens = np.linalg.norm(np.roll(xy, -1, axis=1) - np.roll(xy, 1, axis=1), axis=2)
        height = np.abs(normal[:, 2:3]) / np.maximum(lens, 1e-8)
        ink = np.any((w * height[fi] < 1.1) & edge_mask[fi], axis=1)
        colors[ink] = [34, 54, 66]
    if mode == "checker":
        coord = np.einsum("ij,ijk->ik", w, view["uv"][fi])
        parity = np.floor(coord * 48).sum(1) % 2
        colors *= np.where(parity[:, None] == 0, [0.15, 0.41, 0.45], [1.0, 1.0, 1.0])
    if combined:
        head = fi < len(tri)
        hair = fi >= len(tri) + len(body_tri)
        skin = np.array(maps["Skin"][0, 0], float)
        colors[~head & ~hair] = skin
        uv = np.einsum("ij,ijk->ik", w[head], view["uv"][fi[head]])
        rgb = colors[head]
        for slot, name in enumerate(c.EXPORT_PART_SLOTS):
            keep = slots[fi[head]] == slot
            tex = maps[name]
            x, y = (np.clip(uv[keep], 0, 0.999999) * len(tex)).astype(int).T
            rgb[keep] = tex[-1 - y, x, :3]
            if not slot:
                sdf = maps["FaceSDF_Map"][-1 - y, x, 0] / 255
                rgb[keep] *= (1 - (1 - shade(sdf, 35))[:, None] * [0.38, 0.48, 0.36]) ** (1 / 2.2)
        colors[head] = rgb
        material = ref["materials"][fi[hair] - len(tri) - len(body_tri)]
        base = np.tile([104.0, 206.0, 190.0], (len(material), 1))
        base[material == "Hair.white"] = [222, 249, 241]
        base[material == "Cloth.dark"] = [47, 57, 74]
        colors[hair] = base * (0.55 + 0.45 * light[hair, None])
    canvas = np.empty((size, size, 3), np.uint8)
    canvas[:] = [39, 46, 58]
    canvas[valid] = np.clip(colors, 0, 255).astype(np.uint8)
    image = Image.fromarray(canvas)
    if mode == "neck":
        draw = ImageDraw.Draw(image)
        pts = transform(ref["body"][ref["ring"]])
        for j, (x, y, depth) in enumerate(pts):
            color = "#31fbd0" if depth <= np.median(pts[:, 2]) else "#437b87"
            draw.line([tuple(pts[j - 1, :2]), (x, y)], fill=color, width=2)
            draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=color, outline="#062b36", width=2)
    return image


def sheet(work, cases):
    from PIL import Image, ImageDraw, ImageFont

    ref = c.load_npz_strict(OUT / "interfaces.npz")
    _, a, _ = masters.load_approved(MASTER)
    canvas = Image.new("RGB", (2100, 106 + 656 * len(cases)), (17, 22, 30))
    draw = ImageDraw.Draw(canvas)
    font = __import__("total_core.paths", fromlist=["resolve_system_font"]).resolve_system_font("segoeui.ttf")

    def label(x, y, title, size=18, fill="#dde5ed"):
        draw.text((x, y), title, font=ImageFont.truetype(str(font), size), fill=fill)

    def tile(i, y, image, title):
        x = 20 + i * 295
        canvas.paste(image.resize((282, 282), Image.Resampling.LANCZOS), (x, y))
        label(x, y + 282, title)

    label(20, 10, "TOTALHEAD    /    M3       •       BLIND  ASSEMBLY  REVIEW", 32)
    label(
        20,
        58,
        "Input portrait   /   clean GLB replay + binding maps   /   Mint body and hair are fit controls, not predicted parts   /   neck ring shown through mesh",
        21,
        "#91bcc7",
    )
    for j, (code, folder) in enumerate(cases.items()):
        v = c.load_npz_strict(folder / "visual.npz")
        posed = c.load_npz_strict(folder / "posed.npz")
        maps = {name: np.asarray(Image.open(folder / "asset" / (name + ".png"))) for name in m2.MAPS}
        y = 101 + 656 * j
        tile(0, y, Image.open(folder / "input.png"), code + "    /    Reference")
        for i, theta in enumerate((-74, 0, 74)):
            tile(i + 1, y, m2.render(v, maps, "neutral", theta), f"Light   {theta:+d} deg")
        for i, (mode, angle, title) in enumerate(
            (
                ("clay", 34, "Clay   /   3Q"),
                ("wire", 0, "Wire   /   cage"),
                ("checker", 78, "Checker   /   bake UV"),
            )
        ):
            tile(i + 4, y, diagnostic(v, posed, ref, a, maps, mode, angle), title)
        y += 318
        for i, (pose, title) in enumerate(
            (
                ("half", "Blink   /   50%"),
                ("blink", "Blink   /   100%"),
                ("jaw", "Jaw open"),
                ("smile", "Smile + brow"),
            )
        ):
            tile(i, y, m2.render(v, maps, pose, 42, 0, True), title)
        for i, (mode, angle, title) in enumerate(
            (
                ("mount", 22, "Scalp   /   artist hair"),
                ("neck", 16, "Neck   /   16 anchors"),
                ("game", 0, "Game camera"),
            )
        ):
            tile(i + 4, y, diagnostic(v, posed, ref, a, maps, mode, angle), title)
    canvas.save(work / "sheet.png")


def publish(work):
    from total_head.assembly import critic

    records = split_records()
    ordering = sorted(CASES, key=lambda n: hashlib.sha256(("blind-m3|" + n).encode()).digest())
    selected = {}
    results = {}
    for i, name in enumerate(ordering):
        group = work / name
        info = masters.read_json(group / "selection.json")
        code = "Panel " + chr(65 + i)
        path = group / info["selected"]
        audit = info["audit"]
        meta = audit["input"]
        if len(info["history"]) > critic.LIMIT or critic.gate_errors(audit):
            raise ValueError("Selection failed audit")
        if meta["sample_id"] != name or meta["checkpoint_sha256"] != c.sha256_file(
            PACKETS.parent / "best.pt"
        ):
            raise ValueError("Packet lineage mismatch")
        if c.sha256_file(path / "asset/asset.json") != audit["asset_sha256"]:
            raise ValueError("Unverified manifest revision")
        manifest = masters.read_json(path / "asset/asset.json")
        c.validate_asset_manifest(manifest)
        for file, expected in manifest["files"].items():
            if c.sha256_file(path / "asset" / file) != expected:
                raise ValueError("Asset changed after validation")
        selected[code] = path
        results[name] = {**records[name], **info, "blind_label": code}
    sheet(work, selected)
    runs = OUT / "runs"
    runs.mkdir(exist_ok=True)
    key = hashlib.sha256(
        (
            c.sha256_file(work / "sheet.png") + "".join(r["audit"]["asset_sha256"] for r in results.values())
        ).encode()
    ).hexdigest()[:16]
    final = runs / key
    for name, item in results.items():
        chosen = selected[item["blind_label"]]
        dest = work / "delivery" / name
        dest.parent.mkdir(exist_ok=True)
        shutil.copytree(chosen / "asset", dest)
        item["asset"] = (final / "delivery" / name).relative_to(ROOT).as_posix()
    report = {
        "schema": c.INTENT_SCHEMA_V1,
        "status": "pass",
        "engine_status": "pending",
        "asset_status": "review_required",
        "blind_review": "pending",
        "run": final.relative_to(ROOT).as_posix(),
        "sheet_sha256": c.sha256_file(work / "sheet.png"),
        "families": len(results),
        "overlap_with_train_families": 0,
        "lineage_manifest_sha256": c.sha256_file(
            ROOT / "runs/m0_lineage_audit/clean_training_manifest_v1.json"
        ),
        "scope": "OOF dev packet-to-asset integration, not a blind test estimate. CPU GLB replay; identity and image likeness not certified. All portrait sizes remain uncalibrated.",
        "diagnosis": "One-sided contour distances and aperture error in pixels against predicted visible masks and curves, not GT. Grades A <=2, B <=5, C >5. Missing eye evidence is unscored. Edits use canonical units.",
        "assembly": "Mint native upper body neck cut and evaluated HairDeck fixtures, not predicted parts. Ordered comparison in master meters, no registration. Hair BVH excludes scalp contact and posterior skin; no claim of whole-body collision freedom.",
        "cases": results,
    }
    c.atomic_write_json(work / "report.json", report)
    work.rename(final)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        preview = Path(tmp) / "sheet.png"
        shutil.copyfile(final / "sheet.png", preview)
        os.replace(preview, OUT / "sheet.png")
    c.atomic_write_json(OUT / "report.json", report)
    print("M3 PASS", final)


def main():
    from concurrent.futures import ThreadPoolExecutor

    OUT.mkdir(parents=True, exist_ok=True)
    split_records()
    blender("extract", OUT, MASTER)
    with tempfile.TemporaryDirectory(dir=OUT) as temp:
        work = Path(temp) / "release"
        work.mkdir()
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(process, work / name, name) for name in CASES]
            for job in jobs:
                job.result()
        publish(work)


if __name__ == "__main__":
    if "--" in sys.argv:
        mode, d, p = sys.argv[sys.argv.index("--") + 1 :]
        if mode == "extract":
            extract(Path(d))
        elif mode == "prepare":
            m2.prepare(Path(d), Path(p), False)
            prepare_mount(Path(d), Path(p))
        elif mode == "sockets":
            check_sockets(Path(d), Path(p))
        else:
            m2.build(Path(d), Path(p))
            check_sockets(Path(d), Path(p))
    else:
        main()
