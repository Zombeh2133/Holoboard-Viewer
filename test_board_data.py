import unittest
from board_data import demo,Snapshot,ALLOWED
class Tests(unittest.TestCase):
    def test_pairs_and_geometry(self):
        s=demo();r,p,w=s.board('demo-ina');self.assertEqual(p,{'S-001':'demo-card'});self.assertEqual(len(r),7);self.assertFalse(w);self.assertEqual(s.master.board_positions('demo-ina')['S-001'],(0,0));self.assertEqual(s.master.connector('demo-card')[2],[(0,1),(0,2)])
    def test_mismatch(self):
        s=demo();s.boards['demo-ina']['connectedSkillTreeNodeCardIds']=[];self.assertTrue(s.board('demo-ina')[2]);self.assertEqual(s.board('demo-ina')[1],{})
    def test_missing_board(self):
        s=demo();x=Snapshot({'userCharacterList':[{'characterId':'unknown'}]},s.master);self.assertEqual(x.ids,['unknown']);self.assertTrue(x.board('unknown')[2])
    def test_read_only(self):
        self.assertEqual(ALLOWED,{'rpc.api.Auth/Login','rpc.api.Master/Get','rpc.api.User/Get'})
    def test_coverage_and_potential(self):
        s=demo();m=s.master;card='demo-card';cid='demo-ina'
        self.assertEqual(m.active_connector(card,{'potentialUpgradeCount':4})['level'],1)
        self.assertEqual(m.active_connector(card,{'potentialUpgradeCount':5})['level'],2)
        self.assertIsNone(m.active_connector(card,{}))
        self.assertEqual(m.coverage(cid,'S-001',card,s.owned[card]),{'R-001','R-002'})
        self.assertEqual(len(s.node_sources(cid,'R-001')),1)
        self.assertEqual(s.node_sources(cid,'R-003'),[])
        self.assertEqual(s.node_sources(cid,'R-001',{}),[])
        self.assertEqual(s.board(cid)[1],{'S-001':card})
    def test_paths(self):
        m=demo().master;edges=m.paths('demo-ina')
        self.assertIn(('S-001','R-001'),edges)
        self.assertNotIn(('S-001','R-003'),edges)
if __name__=='__main__':unittest.main()
