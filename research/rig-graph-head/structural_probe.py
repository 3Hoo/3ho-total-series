"""Non-geometric prerequisite study; the inputs are anonymous records, not images."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from torch import nn
import torch.nn.functional as F

ROLES = ('skin', 'orbit', 'eye', 'upper_lid', 'lower_lid', 'brow', 'lash')
R = len(ROLES)
MODES = ('local', 'context', 'typed')
FAMILIES = {'train': list(range(48)), 'dev': list(range(48, 60)), 'test': list(range(60, 84))}
SEEDS = (17, 43, 71)


def corpus(split, repeats):
    proto = np.random.default_rng(1138).normal(size=(R, 10))
    proto[4] = .78 * proto[3] + .22 * proto[4]
    proto[6] = .67 * proto[5] + .33 * proto[6]
    xs, ys, ps, fs = [], [], [], []
    for fid in FAMILIES[split]:
        rng = np.random.default_rng(82000 + fid)
        style = rng.normal(0, .8, 10)
        mix = np.eye(10) + rng.normal(0, .11, (10, 10))
        lash_prob = rng.uniform(.2, .9)
        for _ in range(repeats):
            role, parent, group = [0], [-100], [2]
            for side in (0, 1):
                socket = len(role)
                role.extend([1, 2, 3, 4, 5]); parent.extend([0, socket, socket, socket, socket]); group.extend([side]*5)
                if rng.random() < lash_prob:
                    role.append(6); parent.append(socket+2); group.append(side)
            n = len(role); perm = rng.permutation(n); idx = np.argsort(perm)
            appearance = proto[role] @ mix + style + rng.normal(0, .44, (n, 10))
            grouping = rng.normal(size=(3, 6))[group] + rng.normal(0, .36, (n, 6))
            x = np.zeros((13, 16), np.float32); x[:n] = np.c_[appearance, grouping][perm]
            y = np.full(13, -100); y[:n] = np.array(role)[perm]
            p = np.full(13, -100); p[:n] = [idx[parent[i]] if parent[i] >= 0 else -100 for i in perm]
            xs.append(x); ys.append(y); ps.append(p); fs.append(fid)
    return tuple(torch.from_numpy(np.asarray(a)) for a in (xs, ys, ps, fs))


class GraphHead(nn.Module):
    def __init__(self, mode, width=48):
        super().__init__(); self.mode = mode
        self.embed = nn.Sequential(nn.Linear(16, width), nn.GELU(), nn.Linear(width, width))
        self.attn = nn.MultiheadAttention(width, 4, batch_first=True)
        self.norm = nn.LayerNorm(width)
        self.roles = nn.Linear(width, R)
        self.child = nn.Linear(width, width); self.parent = nn.Linear(width, width)
        self.compat = nn.Parameter(torch.zeros(R, R)) if mode == 'typed' else None

    def forward(self, x, valid):
        h = self.embed(x)
        if self.mode == 'local':
            b,n,d=h.shape; u=h.reshape(b*n,1,d); c=self.attn(u,u,u,need_weights=False)[0].reshape_as(h)
        else:
            c=self.attn(h,h,h,key_padding_mask=~valid,need_weights=False)[0]
        h = self.norm(h+c); roles = self.roles(h)
        scores = self.child(h) @ self.parent(h).transpose(-1,-2) / h.size(-1)**.5
        if self.compat is not None:
            q=roles.softmax(-1); scores=scores+(q @ self.compat) @ q.transpose(-1,-2)
        forbidden = ~valid[:,None,:] | torch.eye(x.size(1), dtype=torch.bool, device=x.device)
        return roles, scores.masked_fill(forbidden,-1e4)


def eval_counts(model, tensors, device, shuffled=False):
    x,y,p,f=tensors; result=[];model.eval()
    with torch.no_grad():
        for fid in f.unique():
            sel=f==fid; a,b,c=(v[sel].to(device) for v in (x,y,p));valid=b!=-100
            if shuffled:
                a=a.clone(); g=torch.Generator().manual_seed(912+int(fid))
                for i,k in enumerate(valid.sum(1).tolist()): a[i,:k]=a[i,torch.randperm(k,generator=g)]
            u,v=model(a,valid); pred=u.argmax(-1); cm=torch.bincount((b[valid]*R+pred[valid]),minlength=R*R).reshape(R,R)
            ok=c!=-100; result.append([int(fid),cm.cpu().tolist(),int(((v.argmax(-1)==c)&ok).sum()),int(ok.sum())])
    return result


def scores(rows):
    cm=np.stack([r[1] for r in rows]).sum(0);return [float((2*cm.diagonal()/(cm.sum(0)+cm.sum(1)).clip(1)).mean()),sum(r[2] for r in rows)/sum(r[3] for r in rows)]


def main():
    ap=argparse.ArgumentParser();ap.add_argument('mode',choices=MODES);ap.add_argument('--out',type=Path,required=True);ap.add_argument('--sealed',action='store_true');a=ap.parse_args()
    dev='cuda' if torch.cuda.is_available() else 'cpu';torch.set_num_threads(1);torch.use_deterministic_algorithms(True);torch.backends.mha.set_fastpath_enabled(False)
    a.out.mkdir(parents=True,exist_ok=True);train=corpus('train',64);ev=corpus('test' if a.sealed else 'dev',32);by_seed=[];control=[]
    for seed in SEEDS:
        torch.manual_seed(seed);model=GraphHead(a.mode).to(dev);file=a.out/f'{a.mode}-{seed}.pt'
        if a.sealed:
            model.load_state_dict(torch.load(file,weights_only=True,map_location=dev))
        else:
            opt=torch.optim.AdamW(model.parameters(),lr=.002,weight_decay=.01);g=torch.Generator().manual_seed(7100+seed)
            model.train()
            for _ in range(200):
                ids=torch.randint(len(train[0]),(48,),generator=g);x,y,p=[v[ids].to(dev) for v in train[:3]];u,v=model(x,y!=-100)
                loss=F.cross_entropy(u.flatten(0,1),y.flatten())+F.cross_entropy(v.flatten(0,1),p.flatten());opt.zero_grad(set_to_none=True);loss.backward();opt.step()
            torch.save(model.state_dict(),file)
        by_seed.append(eval_counts(model,ev,dev)); control.append(eval_counts(model,ev,dev,True))
    metric=np.mean([scores(rows) for rows in by_seed],axis=0)
    name=f'{a.mode}-'+('test' if a.sealed else 'dev')+'.json'
    (a.out/name).write_text(json.dumps(dict(mode=a.mode,seeds=SEEDS,split='test' if a.sealed else 'dev',families=FAMILIES,steps=200,seed_scores=[scores(v) for v in by_seed],shuffled=[scores(v) for v in control],counts=by_seed,device=dev,torch=torch.__version__,params=sum(p.numel() for p in model.parameters()),source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())),encoding='utf8')
    print('METRIC role_macro_f1=%.8f\nMETRIC attachment_accuracy=%.8f'%tuple(metric))

if __name__=='__main__':main()
