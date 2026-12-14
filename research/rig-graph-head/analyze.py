import json
from pathlib import Path
import sys
import numpy as np
from structural_probe import MODES, SEEDS, FAMILIES, ROLES


def analyze(folder):
    out={}; arrays={};rng=np.random.default_rng(81019)
    for mode in MODES:
        d=json.loads((folder/f'{mode}-test.json').read_text());dev=json.loads((folder/f'{mode}-dev.json').read_text())
        assert d['split']=='test' and d['seeds']==list(SEEDS) and d['source_sha256']==dev['source_sha256']
        assert all([entry[0] for entry in rows]==FAMILIES['test'] for rows in d['counts'])
        cm=np.asarray([[r[1] for r in rows] for rows in d['counts']]);edges=np.asarray([[r[2:] for r in rows] for rows in d['counts']]);arrays[mode]=(cm,edges)
        summed=cm.sum((0,1)); class_f1=2*summed.diagonal()/(summed.sum(0)+summed.sum(1));out[mode]={'params':d['params'],'dev':np.mean(dev['seed_scores'],0).tolist(),'test':np.mean(d['seed_scores'],0).tolist(),'test_by_seed':d['seed_scores'],'shuffled_test':np.mean(d['shuffled'],0).tolist(),'test_role_f1_pooled':dict(zip(ROLES,class_f1))}
    def sample(mode,idx):
        cm,edges=arrays[mode];c=cm[:,idx].sum(2);e=edges[:,idx].sum(2);f=(2*c.diagonal(axis1=-2,axis2=-1)/(c.sum(-1)+c.sum(-2)).clip(1)).mean(-1);return np.stack([f,e[...,0]/e[...,1]],-1).mean(0)
    idx=rng.integers(0,len(FAMILIES['test']),size=(2500,len(FAMILIES['test'])));out['paired_family_delta_ci95']={}
    for left,right in [('context','local'),('typed','context')]:out['paired_family_delta_ci95'][f'{left}-{right}']=np.quantile(sample(left,idx)-sample(right,idx),[.025,.975],axis=0).T.tolist()
    return out

if __name__=='__main__':
    root=Path(sys.argv[1]);res=analyze(root);(root/'summary.json').write_text(json.dumps(res,indent=2));print(json.dumps(res,indent=2))
