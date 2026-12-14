"""Run a released image-conditioned head generator. A latent is not an eye mesh."""
import argparse
import json
import os
import sys
from pathlib import Path
import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parent))
from portrait import digest,load,portrait_box

DINO='36e4deffbaef061a2576705b0c36f93621e2ae20bf6274694821b0b492551b51'
DIT='10143fd11c43651ecd3c8109256f47b9703b5eaf9b5ae50ee28545132424730d'
VAE='6459f9704e1f93d50aebbc22221bfbbefa80d51b46531afc4315455118c77248'


def verified(path,sha):
    if not path.is_file() or digest(path)!=sha:raise ValueError(f'Missing or mismatched checkpoint: {path.name}; expected SHA256 {sha}')
    return path


def state(path):
    s=torch.load(path,map_location='cpu',mmap=True,weights_only=True)
    return {k.removeprefix('_orig_mod.'):v for k,v in s.items()}


@torch.inference_mode()
def sample(a):
    from flow_matching.models.flow import TOPOSDiT
    from flow_matching.samplers import FlowEulerCfgSampler
    dit_path=verified(a.topos/'pretrained_ckpt/TOPOS-DiT.model.pth',DIT);dino_path=verified(a.dino,DINO)
    im,data=load(a.observation);box=portrait_box(im,data);head=im.crop(box)
    a.out.mkdir(parents=True,exist_ok=False);head.save(a.out/'condition.png')
    images={'witch':head}
    if a.control:
        ablated=head.copy()
        for eye in data['eyes'].values():
            x0,y0,x1,y1=eye['crop']['bbox_xyxy_px'];rect=(x0-box[0],y0-box[1],x1-box[0],y1-box[1]); patch=head.crop(rect)
            ablated.paste(patch.resize((1,1),Image.Resampling.BOX).resize(patch.size),rect)
        ablated.save(a.out/'eye-region-ablated.png');images['ablated']=ablated
    encoder=torch.hub.load(str(a.dino_src),'dinov2_vitl14_reg',pretrained=False,source='local');encoder.load_state_dict(state(dino_path));encoder.eval().cuda(); conds={}
    for key,image in images.items():
        x=torch.from_numpy(np.array(image.resize((518,518),Image.Resampling.LANCZOS),dtype=np.float32)/255).permute(2,0,1)[None].cuda()
        x=(x-x.new_tensor([.485,.456,.406])[None,:,None,None])/x.new_tensor([.229,.224,.225])[None,:,None,None]
        f=encoder(x,is_training=True)['x_prenorm'];conds[key]=F.layer_norm(f,f.shape[-1:])
    del encoder;torch.cuda.empty_cache()
    model=TOPOSDiT(in_channels=32,model_channels=1024,num_latents=1513,cond_channels=1024,out_channels=32,num_blocks=24,num_heads=16,num_head_channels=64,mlp_ratio=4,pe_mode='ape',qk_rms_norm=True,qk_rms_norm_cross=False)
    model.load_state_dict(state(dit_path));model.eval().cuda()
    noise=torch.randn(1,1513,32,device='cuda',generator=torch.Generator(device='cuda').manual_seed(a.seed));zs={}
    for key,cond in conds.items():
        with torch.autocast('cuda',dtype=torch.bfloat16):
            z=FlowEulerCfgSampler(1e-5).sample(model,noise=noise.clone(),cond=cond,neg_cond=torch.zeros_like(cond),cfg_strength=3.,steps=50,verbose=False).samples[0].float().cpu()
        if z.shape!=(1513,32) or not torch.isfinite(z).all():raise ValueError('invalid TOPOS latent')
        np.save(a.out/f'{key}-latent.npy',z.numpy(),allow_pickle=False);zs[key]=z
    info={'scope':'TOPOS fixed-topology head prior, sampled latent; not a decoded or rigged mesh','source_sha256':data['image']['sha256'],'image':data['image']['path'],'crop_xyxy':box,'condition_sha256':digest(a.out/'condition.png'),'observation_sha256':digest(a.observation),'topos_dit_sha256':DIT,'dinov2_reg4_sha256':DINO,'seed':a.seed,'steps':50,'cfg_strength':3.,'backend':'sdpa','sampler_precision':'bf16 autocast','latent_shape':list(zs['witch'].shape),'latent_sha256':digest(a.out/'witch-latent.npy'),'torch':torch.__version__,'device':torch.cuda.get_device_name(),'peak_torch_bytes':torch.cuda.max_memory_allocated()}
    if a.control:info['same_noise_eye_region_ablation_relative_l2']=float((zs['witch']-zs['ablated']).norm()/zs['witch'].norm())
    (a.out/'sample.json').write_text(json.dumps(info,indent=2));print(json.dumps(info))


@torch.inference_mode()
def decode(a):
    vae_path=verified(a.vae,VAE)
    if a.deps is not None:sys.path.insert(0,str(a.deps.resolve()))
    from encoders.hgraph import HGraph
    from encoders.models.vae import TOPOSVAE
    from dataset_face import Transform
    z=np.load(a.latent,allow_pickle=False); report=json.loads(a.latent.with_name('sample.json').read_text())
    if digest(a.latent)!=report['latent_sha256'] or z.shape!=(1513,32) or not np.isfinite(z).all():raise ValueError('latent did not match sample report')
    folder=a.topos/'data'; vae=TOPOSVAE(6,32,[4,4,4,3],[512,512,256,256,128],1513,128,8,3,8,False);vae.load_state_dict(state(vae_path));vae.eval().cuda()
    with np.load(folder/'template_vertices.npz') as template: hg=Transform(8,str(folder/'edges.npy'),str(folder/'cluster.npz'))(template)['hgraph']
    graph=HGraph(depth=8,batch_size=1);graph.merge_hgraph([hg]);v=vae.decode_code(torch.from_numpy(z).cuda(),graph.cuda(),8).detach().cpu().numpy()[:,:3]
    lines=(folder/'template.obj').read_text().splitlines();ids=[i for i,line in enumerate(lines) if line.startswith('v ')]
    if len(ids)!=len(v) or not np.isfinite(v).all():raise ValueError('decoded vertices do not match topology')
    for i,pt in zip(ids,v):lines[i]='v '+' '.join(f'{value:.7f}' for value in pt)
    with a.out.open('x',encoding='utf8') as f:f.write('\n'.join(lines)+'\n')


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--topos',type=Path,required=True);sub=ap.add_subparsers(dest='cmd',required=True)
    sp=sub.add_parser('sample');sp.add_argument('--observation',type=Path,required=True);sp.add_argument('--dino-src',type=Path,required=True);sp.add_argument('--dino',type=Path,required=True);sp.add_argument('--out',type=Path,required=True);sp.add_argument('--seed',type=int,default=7301);sp.add_argument('--control',action='store_true')
    dp=sub.add_parser('decode');dp.add_argument('--latent',type=Path,required=True);dp.add_argument('--vae',type=Path,required=True);dp.add_argument('--out',type=Path,required=True);dp.add_argument('--deps',type=Path)
    a=ap.parse_args();sys.path.insert(0,str(a.topos.resolve()));os.environ['ATTN_BACKEND']='sdpa';os.environ['XFORMERS_DISABLED']='1';(sample if a.cmd=='sample' else decode)(a)

if __name__=='__main__':main()
