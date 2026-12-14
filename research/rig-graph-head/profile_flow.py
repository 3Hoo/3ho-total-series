import argparse
import json
import time
from pathlib import Path
import torch
from patch_flow import PatchFlow


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path,required=True);args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True);dest=args.out/'flow-profile.json'
    if dest.exists():raise FileExistsError(dest)
    torch.manual_seed(437);dev='cuda';torch.cuda.reset_peak_memory_stats();m=PatchFlow().to(dev);opt=torch.optim.AdamW(m.parameters())
    image=torch.randn(8,256,384,device=dev);roles=torch.randint(7,(8,48),device=dev);parent=torch.zeros_like(roles);parent[:,0]=-1
    valid=torch.ones_like(roles,dtype=torch.bool);latent=torch.randn(8,48,32,device=dev);torch.cuda.synchronize();start=time.perf_counter()
    for _ in range(5):
        opt.zero_grad(set_to_none=True)
        with torch.autocast(dev,dtype=torch.bfloat16):loss=m.loss(latent,torch.randn_like(latent),torch.rand(8,device=dev),image,roles,parent,valid)
        assert torch.isfinite(loss);loss.backward();opt.step()
    torch.cuda.synchronize();duration=time.perf_counter()-start;z=m.sample(torch.randn_like(latent),image,roles,parent,valid);assert torch.isfinite(z).all()
    r=dict(scope='non-geometric latent velocity module only; visual encoder, layout compiler, geometry, collision and renderer excluded',device=torch.cuda.get_device_name(),torch=torch.__version__,trainable=sum(p.numel() for p in m.parameters()),batch=8,visual_tokens=256,program_tokens=48,latent_width=32,training_steps=5,train_precision='bf16 autocast',optimizer='AdamW',train_seconds=duration,euler_steps=12,peak_torch_allocated_bytes=torch.cuda.max_memory_allocated());print(json.dumps(r))
    with dest.open('x',encoding='utf8') as handle:json.dump(r,handle,indent=2)

if __name__=='__main__':main()
