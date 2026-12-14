"""Research modules; graph-conditioned continuous sampling, not an image-to-mesh product."""
import torch
from torch import nn
from torch.nn import functional as F


class PatchFlow(nn.Module):
    def __init__(self, visual_dim=384, latent_dim=32, roles=7, width=128):
        super().__init__()
        self.obs=nn.Linear(visual_dim,width)
        self.inp=nn.Linear(latent_dim,width)
        self.role=nn.Embedding(roles,width)
        self.clock=nn.Sequential(nn.Linear(1,width),nn.SiLU(),nn.Linear(width,width))
        self.owner=nn.Linear(width,width,bias=False)
        self.local=nn.MultiheadAttention(width,4,batch_first=True)
        self.visual=nn.MultiheadAttention(width,4,batch_first=True)
        self.out=nn.Sequential(nn.LayerNorm(width),nn.Linear(width,width),nn.SiLU(),nn.Linear(width,latent_dim))

    def forward(self, z, t, patches, role, owner, valid):
        h=self.inp(z)+self.role(role)+self.clock(t[:,None,None]); obs=self.obs(patches)
        parent=h.gather(1,owner.clamp_min(0)[...,None].expand_as(h));h=h+self.owner(parent)*(owner>=0)[...,None]
        h=h+self.local(h,h,h,key_padding_mask=~valid,need_weights=False)[0]
        h=h+self.visual(h,obs,obs,need_weights=False)[0]
        return self.out(h)*valid[...,None]

    def loss(self, target, noise, t, patches, role, owner, valid):
        blend=t[:,None,None];z=(1-blend)*noise+blend*target
        v=self(z,t,patches,role,owner,valid)
        return F.mse_loss(v[valid],(target-noise)[valid])

    @torch.no_grad()
    def sample(self, noise, patches, role, owner, valid, steps=12):
        if steps<1: raise ValueError('positive integration steps required')
        z=noise*valid[...,None]
        for i in range(steps):
            t=z.new_full((len(z),),i/steps);z=z+self(z,t,patches,role,owner,valid)/steps
        return z


def opposed_port(ids):
    if len(ids)<2 or len(set(ids))!=len(ids): raise ValueError('expected a distinct oriented boundary sequence')
    return tuple(reversed(ids))


def lid_pair(rest_upper,rest_lower,contact,b,correct_upper,correct_lower):
    gain=b*(1-b)
    return ((1-b)*rest_upper+b*contact+gain*correct_upper,
            (1-b)*rest_lower+b*contact+gain*correct_lower)
