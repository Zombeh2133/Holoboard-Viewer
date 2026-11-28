import unittest
from board_data import demo,Snapshot,ALLOWED
import board_data,json,tempfile
from pathlib import Path
from datetime import datetime,timezone
from unittest.mock import patch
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
class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'last_snapshot.json'
        self.patcher=patch.object(board_data,'SESSION',self.path);self.patcher.start();self.addCleanup(self.patcher.stop)
        self.s=demo()
        self.data={'user':{'publicUserId':'example','authToken':'SECRET'},'userProfile':{'name':'Example','token':'SECRET'},'userCardList':list(self.s.owned.values()),'userCharacterSkillTreeList':list(self.s.boards.values()),'credential':'SECRET'}
    def test_roundtrip_offline(self):
        board_data.save_session('us',self.data,now=datetime(2026,1,1,tzinfo=timezone.utc))
        with patch.object(board_data,'load_master',return_value=(self.s.master,[])) as master,patch.object(board_data,'read_live',side_effect=AssertionError('unexpected login')):
            s,region,when=board_data.load_session()
        master.assert_called_once_with(update=False,offline=True)
        self.assertEqual(region,'us');self.assertEqual(when.year,2026)
        self.assertEqual(s.board('demo-ina')[:2],self.s.board('demo-ina')[:2])
        self.assertEqual(s.owned,self.s.owned)
        self.assertNotIn('SECRET',self.path.read_text())
    def test_failed_save_keeps_last(self):
        board_data.save_session('us',self.data);before=self.path.read_bytes()
        with self.assertRaises(ValueError):board_data.save_session('jp',{})
        self.assertEqual(self.path.read_bytes(),before)
    def test_replaces_latest_and_clear(self):
        self.assertIsNone(board_data.load_session())
        board_data.save_session('us',self.data);board_data.save_session('jp',self.data)
        self.assertEqual(json.loads(self.path.read_text())['region'],'jp')
        board_data.clear_session();self.assertIsNone(board_data.load_session())
    def test_corrupt_file(self):
        self.path.write_text('{bad')
        with self.assertRaises(ValueError):board_data.load_session()
    def test_offline_master_never_downloads(self):
        with patch.object(board_data,'CACHE',Path(self.temp.name)/'master'),patch.object(board_data.urllib.request,'urlopen',side_effect=AssertionError('unexpected request')):
            with self.assertRaises(RuntimeError):board_data.load_master(update=False,offline=True)
if __name__=='__main__':unittest.main()
