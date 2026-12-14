import unittest
import torch
from structural_probe import GraphHead, corpus, FAMILIES
from patch_flow import PatchFlow, lid_pair, opposed_port


class Contract(unittest.TestCase):
    def test_splits_pointers_and_padding(self):
        self.assertEqual(len(set(sum(FAMILIES.values(),[]))),84)
        for split in FAMILIES:
            x,y,p,f=corpus(split,4);self.assertTrue(torch.isfinite(x).all())
            self.assertEqual(set(f.tolist()),set(FAMILIES[split])); self.assertFalse((p[y==-100]>=0).any())
            for roles,owners in zip(y,p):
                for n,parent in enumerate(owners.tolist()):
                    if parent>=0:
                        self.assertEqual(int(roles[parent]),{1:0,2:1,3:1,4:1,5:1,6:3}[int(roles[n])]);self.assertNotEqual(n,parent)

    def test_slot_permutation(self):
        torch.manual_seed(3);x,y,_,_=corpus('dev',2);x=x[:4];valid=y[:4]!=-100;perm=torch.randperm(13)
        for mode in ('local','context','typed'):
            m=GraphHead(mode).eval(); r,o=m(x,valid);u,v=m(x[:,perm],valid[:,perm]);torch.testing.assert_close(u,r[:,perm]);torch.testing.assert_close(v,o[:,perm][:,:,perm])

    def test_flow_mask_graph_and_condition(self):
        torch.manual_seed(8);m=PatchFlow(11,9,width=24)
        noise=torch.randn(2,4,9);img=torch.randn(2,6,11,requires_grad=True);roles=torch.tensor([[0,1,3,0],[0,1,4,5]])
        owners=torch.tensor([[-1,0,1,-1],[-1,0,1,1]]);valid=torch.tensor([[1,1,1,0],[1,1,1,1]],dtype=torch.bool)
        loss=m.loss(torch.randn_like(noise),noise,torch.rand(2),img,roles,owners,valid);loss.backward();self.assertGreater(img.grad.norm().item(),0.)
        a=m.sample(noise,img,roles,owners,valid);b=m.sample(noise,img.flip(0),roles,owners,valid)
        self.assertTrue(torch.isfinite(a).all());self.assertTrue((a[~valid]==0).all());self.assertFalse(torch.allclose(a,b))
        c=m.sample(noise,img,roles,torch.full_like(owners,-1),valid);self.assertFalse(torch.allclose(a,c))

    def test_boundary_and_blink_endpoints(self):
        ids=(21,9,45,17);self.assertEqual(opposed_port(opposed_port(ids)),ids)
        with self.assertRaises(ValueError):opposed_port((4,4))
        u,l,c,cu,cl=torch.randn(5,18,11).unbind(0)
        a,b=lid_pair(u,l,c,0.,cu,cl);self.assertTrue(torch.equal(a,u) and torch.equal(b,l))
        a,b=lid_pair(u,l,c,1.,cu,cl);self.assertTrue(torch.equal(a,b) and torch.equal(a,c))

if __name__=='__main__':unittest.main()
