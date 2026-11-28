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
if __name__=='__main__':unittest.main()
