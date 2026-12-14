from itertools import product
import unittest
import torch
from layout_budget import BudgetDistribution


class SymbolicConstraints(unittest.TestCase):
    def test_exact_support_cost_and_map_against_full_enumeration(self):
        levels=(2,4,8); m=BudgetDistribution(2,[(1,7,'weld')],levels,40)
        oracle={r for r in product(levels,repeat=8) if r[0]==r[2] and r[1]==r[3] and r[4]==r[6] and r[5]==r[7] and r[1]==r[7] and r[0]*r[1]+r[4]*r[5]<=40}
        self.assertEqual({tuple(r) for r in m.levels[m.candidates].tolist()},oracle)
        torch.manual_seed(351); x=torch.randn(7,8,3,requires_grad=True)
        for xi,res in zip(x.detach().tolist(),m.decode(x).tolist()):
            best=max(oracle,key=lambda r:sum(xi[i][levels.index(n)] for i,n in enumerate(r)))
            self.assertEqual(tuple(res),best)
        y=m.decode(x,sample=True);self.assertTrue(all(tuple(r) in oracle for r in y.tolist()));m.nll(x,y).backward();self.assertGreater(x.grad.norm().item(),0.)

    def test_matching_samples_do_not_imply_welding_the_contact(self):
        weld=BudgetDistribution(2,[(0,6,'weld')],(2,4),32); contact=BudgetDistribution(2,[(0,6,'contact')],(2,4),32)
        self.assertTrue(torch.equal(weld.candidates,contact.candidates));self.assertEqual(contact.welds,());self.assertEqual(contact.contacts,((0,6),))

    def test_infeasible_labels_and_nonmanifold_port_requests_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'multiply'):BudgetDistribution(2,[(0,4,'weld'),(0,6,'contact')],(2,4),16)
        with self.assertRaisesRegex(ValueError,'infeasible'):BudgetDistribution(2,[],(4,),12)
        with self.assertRaisesRegex(ValueError,'large'):BudgetDistribution(16,[],(2,4),100)
        m=BudgetDistribution(1,[],(2,4),12)
        with self.assertRaisesRegex(ValueError,'not exactly'):m.nll(torch.zeros(1,4,2),torch.full((1,4),4))
