import copy
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from board_import import plan
from board_checks import checked_plan
from board_batch import apply_nodes
from app_update import parse_manifest,download
from test_board_compare import fixture,CID,A,B

class BatchTests(unittest.TestCase):
    def setup_case(self):
        m,p,d=fixture()
        p['characters'][CID]['selectedNodeIds']=['B-001','B-002','B-003']
        d['materials']={k:100000 for k in m.data['items']}
        d['boardPoints']={m.data['pointIds'][CID]:1000}
        d['userProfile']['exp']=max(x[1] for x in m.data['levels'])
        return m,p,d
    def run_batch(self,m,p,d,mutator=None,cancelled=lambda:False,external=None):
        state=copy.deepcopy(d)
        if external:external(state)
        calls=[]
        def modify(c):
            calls.append(c)
            nodes=state['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']
            if c.kind=='release':nodes.append(c.socket)
            else:nodes.remove(c.socket)
            if mutator:mutator(state)
        approved=checked_plan(p,d,m,'us')[0]
        result=apply_nodes(p,d,m,'us','test',approved,lambda:copy.deepcopy(state),modify,cancelled)
        return result,calls
    def test_unlock_chain(self):
        m,p,d=self.setup_case()
        result,calls=self.run_batch(m,p,d)
        self.assertEqual([c.socket for c in calls],['B-002','B-003'])
        self.assertEqual(result.applied,2)
        self.assertFalse(result.uncertain)
    def test_reset_chain(self):
        m,p,d=self.setup_case()
        d['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']+=['B-002','B-003']
        p['characters'][CID]['selectedNodeIds']=['B-001']
        result,calls=self.run_batch(m,p,d)
        self.assertEqual([c.socket for c in calls],['B-003','B-002'])
        self.assertEqual(result.applied,2)
    def test_stop_collateral(self):
        m,p,d=self.setup_case()
        result,calls=self.run_batch(m,p,d,lambda state:state['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds'].append('R-001'))
        self.assertTrue(result.uncertain);self.assertEqual(len(calls),1)
    def test_cancel_and_drift(self):
        m,p,d=self.setup_case()
        result,calls=self.run_batch(m,p,d,cancelled=lambda:True)
        self.assertEqual(calls,[]);self.assertFalse(result.uncertain)
        result,calls=self.run_batch(m,p,d,external=lambda state:state['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds'].append('R-001'))
        self.assertTrue(result.uncertain);self.assertEqual(calls,[])
    def test_changed_rows_only(self):
        m,p,d=fixture()
        p['characters'][CID]['selectedNodeIds']=['B-001']
        p['characters'][CID]['connectCards']['S-001']=A
        d['userCardList']=[]
        self.assertEqual(plan(p,d)[0],[])
    def test_insufficient_balance(self):
        m,p,d=self.setup_case()
        d['materials']={}
        result,calls=self.run_batch(m,p,d)
        self.assertFalse(result.uncertain);self.assertEqual(calls,[])
        self.assertIn('Insufficient',result.reason)

class UpdateTests(unittest.TestCase):
    def manifest(self,blob=b'MZexample'):
        return {'format':'holoboard-windows-update-v1','version':'0.3.0',
            'sha256':hashlib.sha256(blob).hexdigest(),'size':len(blob),'file':'Holoboard-Viewer.exe'}
    def test_manifest(self):
        doc=self.manifest()
        feed='https://example.com/releases/update-manifest.json'
        info=parse_manifest(doc,feed)
        self.assertEqual(info['url'],'https://example.com/releases/Holoboard-Viewer.exe')
        self.assertIsNone(parse_manifest(doc,feed,'0.3.0'))
        with self.assertRaises(ValueError):parse_manifest(doc,'http://example.com/update-manifest.json')
        with self.assertRaises(ValueError):parse_manifest({**doc,'sha256':'bad'},feed)
        with self.assertRaises(ValueError):parse_manifest({**doc,'file':'https://example.net/payload.exe'},feed)
    def test_verified_download(self):
        blob=b'MZexample';info=parse_manifest(self.manifest(blob),'https://example.com/update-manifest.json')
        with tempfile.TemporaryDirectory() as tmp:
            with patch('app_update.open_url',return_value=io.BytesIO(blob)):
                dest=download(info,tmp)
            self.assertEqual(dest.read_bytes(),blob);dest.unlink()
            with patch('app_update.open_url',return_value=io.BytesIO(b'MZcorrupt')):
                with self.assertRaises(ValueError):download(info,tmp)
            self.assertEqual(list(Path(tmp).iterdir()),[])
if __name__=='__main__':unittest.main()
