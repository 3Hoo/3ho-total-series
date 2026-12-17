"""Score a native source replay against independently stored studio portraits and cages."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.spatial import cKDTree


def rgb(path):
    return np.asarray(Image.open(path).convert('RGB'), dtype=np.float32) / 255


def silhouette(v, faces, camera, pixels=448):
    mat = np.asarray(camera['camera_world'])
    xy = ((v - mat[:3, 3]) @ mat[:3, :2]) / camera['ortho_scale']
    xy = np.round((xy * [1, -1] + 0.5) * pixels).astype(int)
    im = Image.new('1', (pixels, pixels))
    draw = ImageDraw.Draw(im)
    for row in faces:
        draw.polygon([tuple(p) for p in xy[row[row >= 0]]], fill=1)
    return np.asarray(im)


def iou(a, b):
    return int((a & b).sum()) / int((a | b).sum())


def main():
    ap = argparse.ArgumentParser()
    for name in ('reference', 'pose_reference', 'output'):
        ap.add_argument(name, type=Path)
    args = ap.parse_args()
    case, out = args.reference, args.output
    replay = out / 'staging' / case.name
    meta = json.loads((case / 'case.json').read_text('utf8'))
    ref = np.load(case / 'target.npz', allow_pickle=False)
    cand = np.load(replay / 'target.npz', allow_pickle=False)
    rt = np.load(replay / 'reimport.npz', allow_pickle=False)
    parts = meta['quality_evidence']['target_parts']
    head = meta['quality_evidence']['native_head']
    idx = slice(*parts[head]['vertices'])
    vs = ref['vertices'][idx]
    fs = ref['faces'][slice(*parts[head]['faces'])].copy()
    fs[fs >= 0] -= idx.start
    result = dict(asset=case.name, credit=meta['credit'], license=meta['license'], source_url=meta['source_url'],
                  source_sha256=meta['source_sha256'], parts=len(parts), vertex_count=len(ref['vertices']),
                  control='source replay; no model, no fitting, no alignment',
                  glb_scope='evaluated native cage positions and morphs only; no authored UV, materials or rig round-trip',
                  same_connectivity=bool(np.array_equal(cand['faces'], ref['faces'])),
                  same_face_roles=bool(np.array_equal(cand['role'], ref['role'])),
                  same_pose_masks=bool(np.array_equal(cand['mask'], ref['mask'])))
    if not result['same_connectivity'] or not result['same_pose_masks']:
        raise ValueError('Direct vertex reprojection requires known correspondence and mask')
    result['source_vertex_p95_mm'] = float(np.percentile(np.linalg.norm(cand['vertices'] - ref['vertices'], axis=1), 95) * 1000)
    cameras = meta['quality_evidence']['production_render_views']
    masks = [silhouette(vs, fs, cam) for cam in cameras]
    result['views'] = []
    sheet = Image.new('RGB', (3*224, (len(cameras)+2)*254), 'white')
    draw = ImageDraw.Draw(sheet)

    def tile(path, x, y, label):
        with Image.open(path) as im:
            sheet.paste(im.convert('RGB').resize((224, 224)), (x*224, y*254))
        draw.text((x*224+3, y*254+229), label, fill='black')

    for n, cam in enumerate(cameras):
        file = cam['file']
        other = (n+1) % len(cameras)
        a, b, wrong = rgb(case/file), rgb(replay/file), rgb(replay/cameras[other]['file'])
        def rgb_mae(x, y):
            return float(np.abs(x-y).mean() * 255)
        proj = silhouette(rt[f'{head}/neutral'], rt[f'{head}/triangles'], cam)
        wrong_proj = silhouette(rt[f'{head}/neutral'], rt[f'{head}/triangles'], cameras[other])
        result['views'].append(dict(file=file, yaw_deg=cam['yaw_deg'], wrong_yaw_deg=cameras[other]['yaw_deg'],
                                    rgb_mae_8bit=rgb_mae(a,b), wrong_view_mae_8bit=rgb_mae(a,wrong),
                                    native_skin_cage_iou=iou(masks[n],proj), wrong_view_cage_iou=iou(masks[n],wrong_proj)))
        for x, (p, label) in enumerate([(case/file, 'Reference'),(replay/file, '3D source replay'),(replay/cameras[other]['file'], 'Wrong camera')]):
            tile(p, x, n, f'{label}: {p.stem}')
    result['poses'] = {}
    labels = meta['channel_order']
    for k, label in enumerate(labels):
        mask = ref['mask'][:,k]
        if not mask.any():
            result['poses'][label] = {'status':'no ground truth'}
            continue
        other = {'blink.L':'blink.R', 'blink.R':'blink.L'}.get(label,'neutral')
        errors, wrong_errors, signals, roundtrip = [], [], [], []
        for name,ranges in parts.items():
            span = slice(*ranges['vertices'])
            gt = ref['vertices'][span] + ref['delta'][span,k]
            disp = np.linalg.norm(ref['delta'][span,k],axis=1)
            active = mask[span] & (disp > 1e-4)
            posed = rt[f'{name}/{label}']
            neutral = rt[f'{name}/neutral']
            native = ref['vertices'][span]
            d0, indices = cKDTree(neutral).query(native)
            if d0.max() > 1e-5:
                raise ValueError(f'No neutral vertex correspondence for {name}: {d0.max()} m')
            roundtrip.extend(d0.tolist())
            errors.extend(np.linalg.norm(posed[indices] - gt, axis=1)[active])
            wrong_errors.extend(np.linalg.norm(rt[f'{name}/{other}'][indices] - gt, axis=1)[active])
            signals.extend(disp[active])
        if not signals:
            raise ValueError(f'Pose {label} has no measured movement')
        def rms(xs):
            return float(np.sqrt(np.mean(np.square(xs))))
        row = dict(active_vertices=len(signals),signal_rms_mm=1000*rms(signals),
                   roundtrip_neutral_max_mm=1000*max(roundtrip), posed_rms_error_mm=1000*rms(errors),
                   relative_error=rms(errors)/rms(signals), wrong_pose=other, wrong_relative_error=rms(wrong_errors)/rms(signals))
        result['poses'][label] = row
        if label in ('blink.L', 'blink.R'):
            y = len(cameras)+k
            for x,(p, caption) in enumerate([(args.pose_reference/f'{label}.png','Reference'),(out/'logs'/case.name/f'{label}.png','Replay'),(out/'logs'/case.name/f'{other}.png','Swapped')]):
                tile(p,x,y,f'{caption}: {p.stem}')
            a, b, wrong = (rgb(p) for p in [args.pose_reference/f'{label}.png',out/'logs'/case.name/f'{label}.png',out/'logs'/case.name/f'{other}.png'])
            row['review_image_diagnostic'] = dict(status='unscored: no calibrated pose camera for stored review image',
                                                  raw_mae_8bit=rgb_mae(a,b), swapped_raw_mae_8bit=rgb_mae(a,wrong))
    sheet.save(out/'comparison.jpg',quality=94)
    result['reference_target_sha256'] = hashlib.sha256((case/'target.npz').read_bytes()).hexdigest()
    (out/'scores.json').write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)+'\n',encoding='utf8')
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
