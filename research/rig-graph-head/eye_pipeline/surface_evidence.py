"""Lift observed 2D marks onto a pretrained monocular visible-surface prediction, not a mesh."""
import argparse
import json
from pathlib import Path
import sys
import numpy as np
import torch
from PIL import Image, ImageDraw
from scipy.ndimage import map_coordinates

sys.path.insert(0,str(Path(__file__).resolve().parent))
from portrait import digest,load,portrait_box

WEIGHTS='3eefd4abb2102f38f12b2d1992e5ff15e4923e5431c67dd494afe157e0111cd5'


def lift(z,mask,K,points,box):
    px=np.asarray(points,dtype=np.float64)-np.array(box[:2]);xy=(px+.5)/[z.shape[1],z.shape[0]]
    yx=px[:,::-1].T;valid=map_coordinates(mask.astype(float),yx,order=1,mode='constant',cval=0)>.999
    depth=map_coordinates(np.where(mask,z,0.),yx,order=1,mode='constant',cval=0)
    if not valid.all() or not np.all(np.isfinite(depth)&(depth>0)):raise ValueError('invalid surface samples on an observed curve')
    return np.c_[(xy-K[:2,2])/K.diagonal()[:2],np.ones(len(xy))]*depth[:,None]


def eye_curves(data):
    for side,eye in data['eyes'].items():
        yield side+'_iris_evidence_center',[eye['iris']['centroid_xy_px']]
        for typ in ('upper_lid','lower_lid','brow','lash'):
            group=eye[typ] if typ.endswith('lid') else eye[typ]['segments']
            for i,seg in enumerate(group):yield f'{side}_{typ}_{i}',seg['points_xy_px']


@torch.inference_mode()
def main():
    p=argparse.ArgumentParser();p.add_argument('--observation',type=Path,required=True);p.add_argument('--moge',type=Path,required=True);p.add_argument('--weights',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    if digest(a.weights)!=WEIGHTS:raise ValueError('unexpected MoGe-2 ViT-L weights')
    sys.path.insert(0,str(a.moge.resolve()));from moge.model.v2 import MoGeModel
    source,data=load(a.observation);model=MoGeModel.from_pretrained(str(a.weights)).cuda().eval();a.out.mkdir(parents=True,exist_ok=False)
    runs={};pics=[];normed=[]
    for tag,size in [('face',4.),('wider',4.65)]:
        box=portrait_box(source,data,size);image=source.crop(box);x=torch.from_numpy(np.array(image,dtype=np.float32)/255.).permute(2,0,1)
        pred=model.infer(x,num_tokens=1600,use_fp16=True); z=pred['depth'].float().cpu().numpy();K=pred['intrinsics'].cpu().numpy();mask=np.isfinite(z)&(z>0)&pred['mask'].cpu().numpy()
        geom={key:lift(z,mask,K,pts,box) for key,pts in eye_curves(data)}
        left=geom['image_left_iris_evidence_center'][0];right=geom['image_right_iris_evidence_center'][0];span=np.linalg.norm(right-left);mean=(left+right)/2
        if span<1e-6:raise ValueError('degenerate relative reference')
        normed.append({k:(v-mean)/span for k,v in geom.items()});np.savez_compressed(a.out/f'{tag}-visible-surface.npz',crop_xyxy=box,depth=z,valid=mask,K_normalized=K,**geom)
        runs[tag]={'box':box,'unit':'camera-frame model depth; not measured real-world scale','eye_sample_span_model_units':float(span),'valid_fraction':float(mask.mean()),'sample_counts':{k:len(v) for k,v in geom.items()}}
        lo,hi=np.quantile(z[mask],[.025,.88]); tone=np.zeros(z.shape,np.uint8);tone[mask]=np.uint8(255*np.clip(1-(z[mask]-lo)/max(hi-lo,1e-9),0,1));dep=Image.fromarray(tone).convert('RGB')
        dr=ImageDraw.Draw(dep)
        for k,pts in eye_curves(data):
            if 'lid_' in k:dr.line([(u-box[0],v-box[1]) for u,v in pts],fill=('#8bffa5' if 'upper_lid' in k else '#ffcf70'),width=1)
        pics.extend([image,dep]);
    zerr=np.concatenate([np.abs(normed[0][k][:,2]-normed[1][k][:,2]) for k in normed[0] if '_lid_' in k]);report={'scope':'Visible surface depth hypothesis only. No backside, eyelid thickness, motion, collision or topology inferred. Crop agreement is not accuracy.','source_sha256':data['image']['sha256'],'weights_sha256':WEIGHTS,'camera_axes':'x right, y down, z forward','runs':runs,'p95_lid_z_change_in_estimated_eye_spans':float(np.quantile(zerr,.95))};(a.out/'evidence.json').write_text(json.dumps(report,indent=2));sheet=Image.new('RGB',(4*260,300),'#1e2530');draw=ImageDraw.Draw(sheet)
    for i,(im,txt) in enumerate(zip(pics,['Input / head crop','MoGe relative depth + lid traces','Input / wider crop','MoGe relative depth + lid traces'])):sheet.paste(im.resize((256,256)),(i*260,0));draw.text((i*260+4,270),txt,fill='white')
    sheet.save(a.out/'depth-review.png');print(json.dumps(report))

if __name__=='__main__':main()
