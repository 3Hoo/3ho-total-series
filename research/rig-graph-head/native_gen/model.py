import math
import torch
from torch import nn
from torch.nn import functional as F
from codec import BLOCK, MAX_FAN, RADIX, POSES


def mlp(a, b, c):
    return nn.Sequential(nn.Linear(a, b), nn.SiLU(), nn.Linear(b, c))


class AdaptLinear(nn.Linear):
    def attach(self, r):
        self.down = nn.Linear(
            self.in_features, r, bias=False, device=self.weight.device
        )
        self.up = nn.Linear(r, self.out_features, bias=False, device=self.weight.device)
        nn.init.zeros_(self.up.weight)

    def forward(self, x):
        y = super().forward(x)
        return y + self.up(self.down(x)) if hasattr(self, "down") else y


class NativeHead(nn.Module):
    def __init__(self, w=96, z=24, pose_count=len(POSES)):
        super().__init__()
        self.z = z
        self.pose_count = pose_count
        self.rgb = AdaptLinear(1024, w)
        self.rank = mlp(32, w, w)
        self.cross = nn.MultiheadAttention(w, 4, batch_first=True)
        self.norm = nn.LayerNorm(w)
        self.context = nn.TransformerEncoderLayer(
            w, 4, w * 2, dropout=0, batch_first=True, norm_first=True
        )
        self.prior = mlp(w, w, 2 * z)
        self.post = mlp(w + 6, w, 2 * z)
        self.geom = nn.Sequential(
            AdaptLinear(w + z, w), nn.SiLU(), nn.Linear(w, w), nn.SiLU()
        )
        self.xyz = nn.Linear(w, 3)
        self.delta = nn.Linear(w, 3 * pose_count)
        self.avail = nn.Linear(w, pose_count)
        self.fan = nn.Linear(w, MAX_FAN + 1)
        self.slot = nn.Embedding(MAX_FAN, w)
        self.face = nn.Sequential(AdaptLinear(w, w), nn.SiLU(), nn.LayerNorm(w))
        self.role = nn.Linear(w, 7)
        self.arity = nn.Linear(w, 2)
        self.part = nn.Embedding(7, w)
        self.arity_emb = nn.Embedding(2, w)
        self.corner = nn.Embedding(3, w)
        self.digit = nn.ModuleList(nn.Linear(w, RADIX) for _ in range(3))
        self.digit_emb = nn.ModuleList(nn.Embedding(RADIX, w) for _ in range(3))
        self.recur = nn.GRUCell(w, w)
        self.length = mlp(w, w, 1)
        nn.init.zeros_(self.length[-1].weight)
        nn.init.zeros_(self.length[-1].bias)

    def adapters(self, r):
        self.requires_grad_(False)
        for mod in list(self.modules()):
            if isinstance(mod, AdaptLinear):
                mod.attach(r)

    def image(self, tokens):
        features = self.norm(self.rgb(tokens))
        return features, self.length(features.mean(1)).squeeze(-1) + math.log(8192)

    def block(self, tokens, starts, n, v=None, valid=None, sample=True, generator=None):
        rgb, logn = self.image(tokens)
        idx = starts[:, None] + torch.arange(BLOCK, device=starts.device)
        rank = idx / (n[:, None] - 1).clamp_min(1)
        freq = 2 ** torch.arange(14, device=idx.device)
        phase = rank[:, :, None] * freq * (2 * math.pi)
        sub = idx.remainder(BLOCK) / (BLOCK - 1)
        feat = torch.cat(
            [
                phase.sin(),
                phase.cos(),
                rank[:, :, None],
                sub[:, :, None],
                sub.sin()[:, :, None],
                (n.log() / 12)[:, None, None].expand_as(rank[:, :, None]),
            ],
            -1,
        )
        emb = self.rank(feat)
        h = self.norm(emb + self.cross(emb, rgb, rgb, need_weights=False)[0])
        h = self.context(h, src_key_padding_mask=(idx >= n[:, None]))
        valid = (idx < n[:, None]) if valid is None else valid
        den = valid.sum(1, keepdim=True).clamp_min(1)
        pooled = (h * valid[:, :, None]).sum(1) / den
        pm, pl = self.prior(pooled).chunk(2, -1)
        pl = pl.clamp(-5, 3)
        mu, lv = pm, pl
        kl = h.new_zeros(())
        if v is not None:
            moments = torch.cat(
                [
                    (v * valid[:, :, None]).sum(1) / den,
                    (v.square() * valid[:, :, None]).sum(1) / den,
                ],
                -1,
            )
            mu, lv = self.post(torch.cat([pooled, moments], -1)).chunk(2, -1)
            lv = lv.clamp(-5, 3)
            kl = (
                0.5
                * (pl - lv + (lv.exp() + (mu - pm).square()) / pl.exp() - 1)
                .sum(-1)
                .mean()
            )
        z = mu + (
            torch.randn(mu.shape, device=mu.device, generator=generator)
            * (0.5 * lv).exp()
            if sample
            else 0
        )
        h = self.geom(torch.cat([h, z[:, None, :].expand(-1, BLOCK, -1)], -1))
        return dict(
            h=h,
            v=self.xyz(h),
            d=self.delta(h).view(*idx.shape, self.pose_count, 3) * 0.05,
            m=self.avail(h),
            fan=self.fan(h),
            kl=kl,
            logn=logn,
        )

    def face_rows(self, h, slots, roles=None, arity=None, offsets=None):
        f = self.face(h + self.slot(slots))
        r = self.role(f)
        a = self.arity(f)
        state = (
            f
            + self.part(r.argmax(-1) if roles is None else roles)
            + self.arity_emb(a.argmax(-1) if arity is None else arity)
        )
        logits = []
        pred = []
        for i in range(3):
            q = state + self.corner.weight[i]
            digits = torch.stack([layer(q) for layer in self.digit], dim=1)
            logits.append(digits)
            ids = digits.argmax(-1) if offsets is None else offsets[:, i, :]
            pred.append(ids)
            state = self.recur(
                sum(layer(ids[:, j]) for j, layer in enumerate(self.digit_emb)), state
            )
        return r, a, torch.stack(logits, 1), torch.stack(pred, 1)


def digits(x):
    return torch.stack([x // (RADIX**2), x // RADIX % RADIX, x % RADIX], -1)


def objective(net, b, sample=True):
    tokens, starts, n, v, d, m, fan, valid, owner, slot, role, rel = b
    p = net.block(tokens, starts, n, v, valid, sample)
    ch = m & valid[:, :, None]
    rigerr = F.smooth_l1_loss(p["d"], d, beta=0.005, reduction="none").mean(-1)
    gain = 1 + 4 * (d.norm(dim=-1) > 0.002)
    rig = (rigerr * gain * ch).sum() / (gain * ch).sum().clamp_min(1)
    losses = {
        "xyz": F.smooth_l1_loss(p["v"][valid], v[valid], beta=0.03),
        "pose": rig,
        "support": (
            F.binary_cross_entropy_with_logits(
                p["m"][ch],
                (d.norm(dim=-1)[ch] > 1e-4).float(),
                pos_weight=p["m"].new_tensor(3.0),
            )
            if ch.any()
            else p["m"].sum() * 0
        ),
        "fan": F.cross_entropy(p["fan"][valid], fan[valid]),
        "size": F.smooth_l1_loss(p["logn"], n.log()),
        "kl": p["kl"],
    }
    acc = {}
    if len(rel):
        ar = (rel[:, 2] > 0).long()
        ok = rel > 0
        target = digits((rel - 1).clamp_min(0))
        r, a, ptr, _ = net.face_rows(
            p["h"].flatten(0, 1)[owner], slot, role, ar, target
        )
        losses.update(
            role=F.cross_entropy(r, role),
            arity=F.cross_entropy(a, ar),
            pointer=F.cross_entropy(ptr[ok].reshape(-1, RADIX), target[ok].flatten()),
        )
        acc = {
            "role_hits": (r.argmax(-1) == role).sum().item(),
            "faces": len(role),
            "pointer_hits": ((ptr.argmax(-1) == target).all(-1) & ok).sum().item(),
            "corners": int(ok.sum()),
        }
    weights = {
        "xyz": 8,
        "pose": 16,
        "support": 0.25,
        "fan": 1,
        "size": 1,
        "kl": 0.015,
        "role": 1,
        "arity": 0.5,
        "pointer": 3,
    }
    loss = sum(val * weights[k] for k, val in losses.items())
    return loss, {k: float(l.detach()) for k, l in losses.items()}, acc
