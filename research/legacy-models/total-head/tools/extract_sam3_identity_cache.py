"""Extract SAM 3 open-vocabulary facial part instance contours, 2D distance-gradient fields, and 6 perceptual identity invariants."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi
import torch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head import contracts as c  # noqa: E402
from total_head.gpu_lease import acquire_gpu_lease  # noqa: E402

SAM3_SRC = (__import__("total_core.paths", fromlist=["resolve_comfy_dir"]).resolve_comfy_dir() / "models/hairdeck/third_party/sam3_src")
SAM3_CKPT = (__import__("total_core.paths", fromlist=["resolve_comfy_dir"]).resolve_comfy_dir() / "models/hairdeck/third_party/weights/sam3/sam3.pt")
CONCEPTS: Tuple[str, ...] = ("eye", "eyebrow", "mouth", "nose", "hair", "ear")
CONCEPT_TO_DYNAMIC_TYPE: Dict[str, int] = {
    "eye": c.DYNAMIC_PART_TYPE_TO_ID["eye_socket"],
    "eyebrow": c.DYNAMIC_PART_TYPE_TO_ID["brow_card"],
    "mouth": c.DYNAMIC_PART_TYPE_TO_ID["oral_nasal"],
    "nose": c.DYNAMIC_PART_TYPE_TO_ID["oral_nasal"],
    "ear": c.DYNAMIC_PART_TYPE_TO_ID["ear_appendage"],
}


def extract_ordered_contour_16(mask_bool: np.ndarray) -> Tuple[np.ndarray, float, float, float]:
    """Extract 16 ordered boundary points in [0, 1]^2 plus (canthal_tilt_deg, upper_arch_skew, aspect_ratio)."""
    h, w = mask_bool.shape
    eroded = ndi.binary_erosion(mask_bool)
    boundary = mask_bool & ~eroded
    ys, xs = np.where(boundary)
    if len(xs) < 4:
        ys, xs = np.where(mask_bool)
    if len(xs) < 2:
        return np.zeros((16, 2), dtype=np.float32), 0.0, 0.5, 0.5

    pts = np.stack([(xs.astype(np.float32) + 0.5) / float(w), (ys.astype(np.float32) + 0.5) / float(h)], axis=-1)
    center = pts.mean(axis=0)
    angles = np.arctan2(pts[:, 1] - center[1], pts[:, 0] - center[0])
    order = np.argsort(angles)
    pts_sorted = pts[order]
    pick = np.linspace(0, len(pts_sorted) - 1, 16).round().astype(np.int32)
    contour16 = pts_sorted[pick]

    # Endpoints along horizontal span: medial -> lateral tilt
    x_min_idx = int(np.argmin(pts[:, 0]))
    x_max_idx = int(np.argmax(pts[:, 0]))
    p_left = pts[x_min_idx]   # smaller image X (viewer left = character right -X)
    p_right = pts[x_max_idx]  # larger image X (viewer right = character left +X)

    # Determine medial vs lateral relative to image midline x=0.5 so tilt > 0 always means upward outer corner (tsurime)!
    if center[0] >= 0.5:
        medial, lateral = p_left, p_right
    else:
        medial, lateral = p_right, p_left
    dx = abs(float(lateral[0] - medial[0]))
    dy_up = float(medial[1] - lateral[1])  # positive when lateral corner is higher (smaller image y) than medial
    tilt_deg = math.degrees(math.atan2(dy_up, max(dx, 1e-4)))

    span_w = max(float(pts[:, 0].max() - pts[:, 0].min()), 1e-4)
    span_h = max(float(pts[:, 1].max() - pts[:, 1].min()), 1e-4)
    aspect = float(np.clip(span_h / span_w, 0.05, 3.0))

    # Upper arch peak horizontal skewness in [0, 1] from medial (0) to lateral (1)
    top_y = float(pts[:, 1].min())
    top_band = pts[pts[:, 1] <= top_y + 0.15 * span_h]
    peak_x = float(top_band[:, 0].mean()) if len(top_band) > 0 else float(center[0])
    if center[0] >= 0.5:
        skew = (peak_x - float(pts[:, 0].min())) / span_w
    else:
        skew = (float(pts[:, 0].max()) - peak_x) / span_w
    skew = float(np.clip(skew, 0.0, 1.0))
    return contour16.astype(np.float32), float(tilt_deg), skew, aspect


def compute_dt_and_grad_128(binary_128: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Return normalized boundary distance D in [0, 1] and 2D gradient (dD/du, dD/dv) on (128, 128)."""
    m = binary_128 > 0
    if not np.any(m):
        return np.zeros((128, 128), dtype=np.float16), np.zeros((2, 128, 128), dtype=np.float16)
    eroded = ndi.binary_erosion(m)
    boundary = m & ~eroded
    if not np.any(boundary):
        boundary = m
    dist_px = ndi.distance_transform_edt(~boundary).astype(np.float32)
    dist_norm = np.clip(dist_px / 32.0, 0.0, 1.0)
    gy, gx = np.gradient(dist_norm)
    mag = np.maximum(np.hypot(gx, gy), 1e-5)
    gu = np.where(dist_px > 0.5, gx / mag, 0.0)
    gv = np.where(dist_px > 0.5, gy / mag, 0.0)
    return dist_norm.astype(np.float16), np.stack([gu, gv], axis=0).astype(np.float16)


def compute_identity_ratios(
    im_rgb_128: np.ndarray,
    eye_instances: List[Dict[str, Any]],
    mouth_instances: List[Dict[str, Any]],
) -> Tuple[np.ndarray, np.ndarray]:
    """Compute 6 SAME_FACE_IDENTITY_METRICS + validity mask."""
    ratios = np.zeros((6,), dtype=np.float32)
    valid = np.zeros((6,), dtype=np.uint8)

    bg = im_rgb_128[0, 0]
    fg = np.linalg.norm(im_rgb_128 - bg[None, None, :], axis=-1) > 0.045
    ys_fg, xs_fg = np.where(fg)
    face_w = max(float(xs_fg.max() - xs_fg.min()) / 128.0, 0.25) if len(xs_fg) > 16 else 0.45
    face_h = max(float(ys_fg.max() - ys_fg.min()) / 128.0, 0.25) if len(ys_fg) > 16 else 0.55

    if eye_instances:
        ratios[0] = float(np.mean([e["tilt_deg"] for e in eye_instances]))
        ratios[1] = float(np.mean([e["arch_skew"] for e in eye_instances]))
        ratios[2] = float(np.mean([e["aspect"] for e in eye_instances]))
        eye_w = float(np.mean([e["box"][2] - e["box"][0] for e in eye_instances]))
        ratios[3] = eye_w / face_w
        valid[0:4] = 1

        if len(eye_instances) >= 2:
            sorted_eyes = sorted(eye_instances, key=lambda e: e["score"], reverse=True)[:2]
            c0 = 0.5 * (sorted_eyes[0]["box"][0] + sorted_eyes[0]["box"][2])
            c1 = 0.5 * (sorted_eyes[1]["box"][0] + sorted_eyes[1]["box"][2])
            inter = abs(c1 - c0)
            if inter > 0.06:
                ratios[4] = inter / face_w
                valid[4] = 1

        if mouth_instances:
            best_m = max(mouth_instances, key=lambda m: m["score"])
            eye_cy = float(np.mean([0.5 * (e["box"][1] + e["box"][3]) for e in eye_instances]))
            mouth_cy = 0.5 * (best_m["box"][1] + best_m["box"][3])
            ratios[5] = abs(mouth_cy - eye_cy) / face_h
            valid[5] = 1

    return ratios, valid


def make_nonstandard_composites(root: Path, out_dir: Path) -> List[Dict[str, Any]]:
    """Build real portrait-derived 1-eye (cyclops) and 3-eye (horizontal & 90-deg vertical forehead third eye) test images."""
    out_dir.mkdir(parents=True, exist_ok=True)
    src_p = root / "data/vipe/renders/vipe_2603_v0.png"
    src2_p = root / "data/vipe/renders/vipe_1509_v0.png"
    created: List[Dict[str, Any]] = []

    if src2_p.exists():
        im = Image.open(src2_p).convert("RGB").resize((256, 256), Image.Resampling.BICUBIC)
        arr = np.asarray(im).copy()
        skin_rgb = tuple(int(x) for x in np.median(arr[192:204, 116:140].reshape(-1, 3), axis=0))
        # Exact full right-side eye box on 256x256 vipe_1509_v0: x in [132, 182], y in [148, 190]
        eye_patch = im.crop((134, 150, 180, 188))

        # 1) Cyclops (1 central eye, lateral eyes & brows cleanly replaced by skin tone)
        cyc = im.copy()
        cyc_dr = ImageDraw.Draw(cyc)
        cyc_dr.rectangle((72, 130, 184, 192), fill=skin_rgb)
        cyc.paste(eye_patch, (105, 150))
        cyc_path = out_dir / "nonstd_cyclops_1eye.png"
        cyc.save(cyc_path)
        created.append({"id": "nonstd_cyclops_1eye", "expected_eyes": 1, "path": cyc_path})

        # 2) Triclops (3 eyes: 2 normal + 1 horizontal central forehead 3rd eye on exposed forehead skin)
        tri_h = im.copy()
        small_eye = eye_patch.resize((34, 26), Image.Resampling.BICUBIC)
        tri_h.paste(small_eye, (111, 114))
        tri_h_path = out_dir / "nonstd_triclops_3eye_horiz.png"
        tri_h.save(tri_h_path)
        created.append({"id": "nonstd_triclops_3eye_horiz", "expected_eyes": 3, "path": tri_h_path})

        # 3) Triclops Vertical 90-deg (Tien-style rotated forehead 3rd eye)
        tri_v = im.copy()
        vert_eye = small_eye.rotate(90, expand=True)
        tri_v.paste(vert_eye, (115, 106))
        tri_v_path = out_dir / "nonstd_triclops_3eye_vert90.png"
        tri_v.save(tri_v_path)
        created.append({"id": "nonstd_triclops_3eye_vert90", "expected_eyes": 3, "path": tri_v_path})

    if src_p.exists():
        created.append({"id": "holdout_eyepatch_1vis", "expected_eyes": 1, "path": src_p})
    return created


def process_single_image_sam3(processor: Any, img_path: Path, score_thresh: float = 0.36) -> Dict[str, Any]:
    im = Image.open(img_path).convert("RGB")
    im_128 = np.asarray(im.resize((128, 128), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
    state = processor.set_image(im)

    sem_masks = np.zeros((6, 128, 128), dtype=np.uint8)
    all_instances: List[Dict[str, Any]] = []
    eye_insts: List[Dict[str, Any]] = []
    mouth_insts: List[Dict[str, Any]] = []

    for c_idx, concept in enumerate(CONCEPTS):
        out = processor.set_text_prompt(state=state, prompt=concept)
        scores = out["scores"].detach().float().cpu().numpy() if "scores" in out else np.zeros((0,), dtype=np.float32)
        masks_t = out["masks"] if "masks" in out else None
        if masks_t is None or len(scores) == 0:
            continue
        masks_128 = (
            torch.nn.functional.interpolate(masks_t.float().view(-1, 1, *masks_t.shape[-2:]), size=(128, 128), mode="bilinear", align_corners=False)
            .squeeze(1)
            .cpu()
            .numpy()
            > 0.5
        )
        # Deduplicate overlapping boxes within same concept
        order = np.argsort(-scores)
        accepted_masks: List[np.ndarray] = []
        for idx in order:
            sc = float(scores[idx])
            if sc < score_thresh:
                continue
            m_b = masks_128[idx]
            area = int(m_b.sum())
            if area < 6:
                continue
            # Reject near-duplicate or nested iris-inside-eye sub-mask (>0.65 IoU or >0.80 containment)
            dup = False
            for prev in accepted_masks:
                inter = int((m_b & prev).sum())
                union = int((m_b | prev).sum())
                min_a = min(area, int(prev.sum()))
                if (union > 0 and (inter / union) > 0.65) or (min_a > 0 and (inter / min_a) > 0.80):
                    dup = True
                    break
            if dup:
                continue
            accepted_masks.append(m_b)
            sem_masks[c_idx] = np.maximum(sem_masks[c_idx], m_b.astype(np.uint8))

            if concept in CONCEPT_TO_DYNAMIC_TYPE:
                ys, xs = np.where(m_b)
                box = [
                    float(xs.min()) / 128.0,
                    float(ys.min()) / 128.0,
                    float(xs.max() + 1) / 128.0,
                    float(ys.max() + 1) / 128.0,
                ]
                c16, tilt, skew, asp = extract_ordered_contour_16(m_b)
                inst = {
                    "concept": concept,
                    "part_type": CONCEPT_TO_DYNAMIC_TYPE[concept],
                    "score": sc,
                    "box": box,
                    "contour16": c16,
                    "tilt_deg": tilt,
                    "arch_skew": skew,
                    "aspect": asp,
                }
                all_instances.append(inst)
                if concept == "eye":
                    eye_insts.append(inst)
                elif concept == "mouth":
                    mouth_insts.append(inst)

    # Distance & gradient fields for (0=eye, 1=eyebrow, 2=mouth, 3=nose)
    dt_all = np.zeros((4, 128, 128), dtype=np.float16)
    grad_all = np.zeros((4, 2, 128, 128), dtype=np.float16)
    for ch in range(4):
        d_f, g_f = compute_dt_and_grad_128(sem_masks[ch])
        dt_all[ch] = d_f
        grad_all[ch] = g_f

    ratios, ratio_valid = compute_identity_ratios(im_128, eye_insts, mouth_insts)

    # Pack up to Q_max = 16 highest-priority instances
    all_instances.sort(key=lambda x: x["score"], reverse=True)
    kept = all_instances[:15]
    n_k = len(kept)
    inst_type = np.zeros((15,), dtype=np.int32)
    inst_is_nose = np.zeros((15,), dtype=np.uint8)
    inst_score = np.zeros((15,), dtype=np.float32)
    inst_box = np.zeros((15, 4), dtype=np.float32)
    inst_c16 = np.zeros((15, 16, 2), dtype=np.float32)
    inst_desc = np.zeros((15, 3), dtype=np.float32)
    for i, it in enumerate(kept):
        inst_type[i] = it["part_type"]
        inst_is_nose[i] = 1 if it["concept"] == "nose" else 0
        inst_score[i] = it["score"]
        inst_box[i] = it["box"]
        inst_c16[i] = it["contour16"]
        inst_desc[i] = [it["tilt_deg"], it["arch_skew"], it["aspect"]]

    return {
        "sem_masks": sem_masks,
        "dt_fields": dt_all,
        "dt_grads": grad_all,
        "identity_ratios": ratios,
        "ratio_valid": ratio_valid,
        "num_instances": np.array(n_k, dtype=np.int32),
        "inst_part_type": inst_type,
        "inst_is_nose": inst_is_nose,
        "inst_score": inst_score,
        "inst_box": inst_box,
        "inst_contour16": inst_c16,
        "inst_shape_desc": inst_desc,
        "eye_count": np.array(len(eye_insts), dtype=np.int32),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clean-manifest", type=Path, default=ROOT / "runs/m0_lineage_audit/clean_training_manifest_v1.json")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "runs/m4_sam3_cache")
    parser.add_argument("--ict-train-limit", type=int, default=80)
    parser.add_argument("--ict-dev-limit", type=int, default=20)
    parser.add_argument("--limit", type=int, default=0, help="0 = full corpus, >0 = smoke limit per source")
    args = parser.parse_args()

    sys.path.insert(0, str(SAM3_SRC))
    from sam3.model.sam3_image_processor import Sam3Processor
    from sam3.model_builder import build_sam3_image_model

    manifest = json.loads(args.clean_manifest.read_text(encoding="utf-8"))
    entries = manifest["entries"]

    vipe_dev = [e for e in entries if e["source"] == "vipe" and e["assigned_split"] == "out_of_family_dev"]
    vipe_train = [e for e in entries if e["source"] == "vipe" and e["assigned_split"] == "train"]
    vipe_rows = vipe_dev + vipe_train
    ict_dev = [e for e in entries if e["source"] == "ict" and e["assigned_split"] != "train"][: args.ict_dev_limit]
    ict_train = [e for e in entries if e["source"] == "ict" and e["assigned_split"] == "train"][: args.ict_train_limit]
    ict_rows = ict_dev + ict_train

    if args.limit > 0:
        vipe_rows = vipe_rows[: args.limit]
        ict_rows = ict_rows[: args.limit]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = args.out_dir / "views"
    cache_dir.mkdir(parents=True, exist_ok=True)
    nonstd_items = make_nonstandard_composites(ROOT, args.out_dir / "nonstandard_eval")

    t0 = time.time()
    processed_views = 0
    nonstd_report: List[Dict[str, Any]] = []
    audit_tiles: List[Tuple[str, Path, Dict[str, Any]]] = []

    with acquire_gpu_lease("m4_sam3_extract", estimated_vram_gib=6.0, exclusive=True), torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        model = build_sam3_image_model(checkpoint_path=str(SAM3_CKPT), load_from_HF=False, device="cuda")
        processor = Sam3Processor(model)

        for row in vipe_rows + ict_rows:
            sid = row["id"]
            for v_idx, r_rel in enumerate(row.get("renders", [])):
                dst_npz = cache_dir / f"{sid}_v{v_idx}.npz"
                img_p = ROOT / str(r_rel).replace("\\", "/")
                if not img_p.exists():
                    continue
                if dst_npz.exists():
                    processed_views += 1
                    continue
                pkt = process_single_image_sam3(processor, img_p)
                c.atomic_save_npz(dst_npz, pkt)
                processed_views += 1
                if len(audit_tiles) < 3 and (sid in ("vipe_1509", "ict_0000") and v_idx == 0):
                    audit_tiles.append((f"{sid}_v0", img_p, pkt))

        for ns in nonstd_items:
            pkt = process_single_image_sam3(processor, ns["path"])
            c.atomic_save_npz(args.out_dir / "nonstandard_eval" / f"{ns['id']}.npz", pkt)
            nonstd_report.append(
                {
                    "id": ns["id"],
                    "expected_eyes": ns["expected_eyes"],
                    "sam3_detected_eyes": int(pkt["eye_count"]),
                    "total_instances": int(pkt["num_instances"]),
                    "canthal_tilt_deg": float(pkt["identity_ratios"][0]),
                }
            )
            audit_tiles.append((f"{ns['id']} (eyes={int(pkt['eye_count'])})", ns["path"], pkt))

        peak_gib = float(torch.cuda.max_memory_allocated() / (1024**3))

    # Build SAM 3 visual diagnostic sheet (anime + globe + 1-eye cyclops + 3-eye triclops!)
    if audit_tiles:
        tw, th = 256, 256
        sheet = Image.new("RGB", (tw * len(audit_tiles), th * 2), (20, 22, 28))
        for col, (label, im_p, pkt) in enumerate(audit_tiles):
            src = Image.open(im_p).convert("RGB").resize((tw, th))
            sheet.paste(src, (col * tw, 0))
            ov = np.asarray(src, dtype=np.float32) * 0.42
            sm_up = (
                torch.nn.functional.interpolate(torch.as_tensor(pkt["sem_masks"][None], dtype=torch.float32), size=(th, tw), mode="nearest")[0].numpy()
            )
            ov[:, :, 1] += sm_up[0] * 175.0; ov[:, :, 2] += sm_up[0] * 195.0  # Eyes -> cyan
            ov[:, :, 0] += sm_up[1] * 200.0; ov[:, :, 1] += sm_up[1] * 160.0  # Brows -> gold
            ov[:, :, 0] += sm_up[2] * 210.0; ov[:, :, 1] += sm_up[2] * 70.0   # Mouth -> coral
            ov[:, :, 0] += sm_up[4] * 140.0; ov[:, :, 2] += sm_up[4] * 120.0  # Hair -> magenta
            ov[:, :, 1] += sm_up[5] * 180.0                                   # Ears -> green
            ov_im = Image.fromarray(np.clip(ov, 0, 255).astype(np.uint8))
            dr = ImageDraw.Draw(ov_im)
            n_inst = int(pkt["num_instances"])
            for k in range(n_inst):
                pts = pkt["inst_contour16"][k] * np.array([tw, th], dtype=np.float32)
                for px, py in pts:
                    dr.ellipse((px - 2, py - 2, px + 2, py + 2), fill=(255, 250, 90))
            dr.text((8, 8), label, fill=(255, 255, 255))
            sheet.paste(ov_im, (col * tw, th))
        sheet.save(args.out_dir / "sam3_audit_sheet.png")

    summary = {
        "processed_views": processed_views,
        "elapsed_s": round(time.time() - t0, 2),
        "peak_vram_gib": round(peak_gib, 3),
        "nonstandard_detections": nonstd_report,
    }
    c.atomic_write_json(args.out_dir / "summary.json", summary)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
