"""Exact categorical subproblem for a small program. No vertices or faces are emitted."""
from itertools import product
import torch
from torch import nn


class BudgetDistribution(nn.Module):
    def __init__(self, patch_count, joins, choices, max_faces, max_states=100000):
        super().__init__()
        choices=tuple(choices); joins=tuple(joins)
        if not choices or any(type(c) is not int or c<1 for c in choices) or sorted(set(choices))!=list(choices):
            raise ValueError('expected increasing positive integer counts')
        if type(patch_count) is not int or patch_count<1:raise ValueError('need rectangular patch factors')
        ports=4*patch_count;parent=list(range(ports))
        def root(i):
            while i!=parent[i]:i=parent[i]
            return i
        def tie(i,j):parent[root(i)]=root(j)
        for i in range(0,ports,4):tie(i,i+2);tie(i+1,i+3)
        consumed=set();welds=[];contacts=[]
        for a,b,kind in joins:
            if kind not in ('weld','contact') or not (0<=a<ports and 0<=b<ports) or a==b or a in consumed or b in consumed:
                raise ValueError('invalid or multiply assigned port')
            consumed.update([a,b]);tie(a,b)
            (welds if kind=='weld' else contacts).append((a,b))
        self.welds=tuple(welds);self.contacts=tuple(contacts)
        roots=sorted({root(i) for i in range(ports)}); groups=[roots.index(root(i)) for i in range(ports)]
        if len(choices)**len(roots)>max_states:raise ValueError('exact subproblem too large; partition or change solver')
        legal=[]
        for idx in product(range(len(choices)),repeat=len(roots)):
            row=[idx[i] for i in groups];cost=sum(choices[row[i]]*choices[row[i+1]] for i in range(0,ports,4))
            if cost<=max_faces:legal.append(row)
        if not legal:raise ValueError('infeasible patch budget')
        self.register_buffer('candidates',torch.tensor(legal,dtype=torch.long));self.register_buffer('levels',torch.tensor(choices))

    def scores(self, logits):
        if logits.ndim!=3 or logits.shape[1:]!=(self.candidates.size(1),len(self.levels)):raise ValueError('expected batch by ports by levels')
        p=torch.arange(self.candidates.size(1),device=logits.device)
        return logits[:,p,self.candidates].sum(-1)

    def nll(self,logits,target_counts):
        if target_counts.shape!=logits.shape[:2]:raise ValueError('expected batch by ports count labels')
        match=(self.levels[self.candidates][None]==target_counts[:,None,:]).all(-1)
        if not (match.sum(-1)==1).all():raise ValueError('target is not exactly one legal program state')
        return nn.functional.cross_entropy(self.scores(logits),match.long().argmax(-1))

    def decode(self,logits,sample=False):
        scores=self.scores(logits);idx=torch.multinomial(scores.softmax(-1),1).flatten() if sample else scores.argmax(-1)
        return self.levels[self.candidates[idx]]
