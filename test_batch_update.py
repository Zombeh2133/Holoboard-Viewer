import copy
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from board_import import plan, ResetGroup, rpc_request
from board_checks import checked_plan
from board_batch import apply_nodes, reset_plan, reset_all_nodes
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
    def test_connector_block_does_not_stop_eligible_node_changes(self):
        m,p,d=self.setup_case()
        board=d['userCharacterSkillTreeList'][0]
        board['releasedSkillTreeNodeGroupIds'].append('S-002')
        board['connectedSkillTreeNodeGroupIds'].append('S-002')
        board['connectedSkillTreeNodeCardIds'].append(B)
        result,calls=self.run_batch(m,p,d)
        self.assertEqual([c.socket for c in calls],['B-002','B-003'])
        self.assertEqual(result.applied,2)
        self.assertFalse(result.uncertain)
        self.assertIn('skipped',result.reason)
        self.assertIn('S-002',result.data['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds'])

    def test_insufficient_balance(self):
        m,p,d=self.setup_case()
        d['materials']={}
        result,calls=self.run_batch(m,p,d)
        self.assertFalse(result.uncertain);self.assertEqual(calls,[])
        self.assertIn('Insufficient',result.reason)

class ResetAllTests(unittest.TestCase):
    def setup_case(self):
        m,p,d=fixture()
        d['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']+=['B-002','B-003']
        # Account-wide reset includes a member absent from the JSON.
        other=copy.deepcopy(d['userCharacterSkillTreeList'][0])
        other['characterId']='chr-00002'
        d['userCharacterSkillTreeList'].append(other)
        return m,p,d

    def test_scope_and_root(self):
        m,p,d=self.setup_case()
        groups,blocked=reset_plan(p,d,m,'us')
        self.assertEqual(groups,[ResetGroup(CID,('B-001','B-002','B-003')),ResetGroup('chr-00002',('B-001','B-002','B-003'))])
        self.assertEqual(blocked,{})
        state=copy.deepcopy(d)
        calls=[]
        def modify(group):
            calls.append(group)
            b=next(b for b in state['userCharacterSkillTreeList'] if b['characterId']==group.character)
            b['releasedSkillTreeNodeGroupIds']=[n for n in b['releasedSkillTreeNodeGroupIds'] if n not in group.nodes]
        result=reset_all_nodes(p,d,m,'us','test',groups,lambda:copy.deepcopy(state),modify)
        self.assertEqual(result.applied,6)
        self.assertFalse(result.uncertain)
        self.assertEqual(len(calls),2)
        self.assertEqual(state['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds'],['S-001'])
        self.assertEqual(state['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeCardIds'],[A])
        self.assertEqual(state['userCharacterSkillTreeList'][1]['releasedSkillTreeNodeGroupIds'],['S-001'])
        self.assertEqual(state['userCharacterSkillTreeList'][1]['connectedSkillTreeNodeCardIds'],[A])
        self.assertEqual(p['characters'][CID]['selectedNodeIds'],['B-002'])
        self.assertEqual(plan(p,result.data)[1],1)

    def test_blocked_socket_and_version(self):
        m,p,d=self.setup_case()
        b=d['userCharacterSkillTreeList'][0]
        b['connectedSkillTreeNodeGroupIds'].append('S-002')
        b['connectedSkillTreeNodeCardIds'].append(B)
        b['releasedSkillTreeNodeGroupIds'].append('S-002')
        groups,blocked=reset_plan(p,d,m,'us')
        self.assertEqual(len(groups),2)
        self.assertIn('S-002',blocked[CID])
        self.assertNotIn('S-002',groups[0].nodes)
        self.assertIn('B-002',groups[0].nodes)
        b['connectedSkillTreeNodeGroupIds'].pop()
        b['connectedSkillTreeNodeCardIds'].pop()
        d['masterVersion']='stale'
        self.assertEqual(reset_plan(p,d,m,'us')[0],[])
        self.assertEqual(reset_plan(p,d,m,'jp')[0],[])

    def test_cancel_stale_and_unexpected(self):
        m,p,d=self.setup_case()
        groups,_=reset_plan(p,d,m,'us')
        state=copy.deepcopy(d)
        calls=[]
        def modify(group):
            calls.append(group)
            state['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']=['S-001']
            state['userCharacterSkillTreeList'][1]['releasedSkillTreeNodeGroupIds']=[]
        result=reset_all_nodes(p,d,m,'us','test',groups,lambda:copy.deepcopy(state),modify,lambda:True)
        self.assertEqual(calls,[])
        self.assertFalse(result.uncertain)
        state['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds'].append('R-001')
        result=reset_all_nodes(p,d,m,'us','test',groups,lambda:copy.deepcopy(state),modify)
        self.assertTrue(result.uncertain)
        self.assertEqual(calls,[])
        state=copy.deepcopy(d)
        result=reset_all_nodes(p,d,m,'us','test',groups,lambda:copy.deepcopy(state),modify)
        self.assertTrue(result.uncertain)
        self.assertEqual(len(calls),1)

    def test_keep_connector_support_and_reset_other_members(self):
        from board_checks import connector_keep_nodes
        pos={'S-001':(0,0),'B-001':(1,0),'B-002':(2,0),'S-002':(3,0),
             'R-001':(0,1),'R-002':(0,2)}
        keep=connector_keep_nodes(pos,set(pos),{'S-002':B})
        self.assertEqual(keep,{'S-001','B-001','B-002','S-002'})
        self.assertNotIn('R-001',keep)
        # Disconnected inferred component still cannot block an unrelated arm.
        keep=connector_keep_nodes(pos,{'B-002','S-002','R-001'},{'S-002':B})
        self.assertIn('B-002',keep)
        self.assertNotIn('R-001',keep)

    def test_bulk_encoding(self):
        class Codec:
            string_field=staticmethod(lambda n,v:(n,v))
            message=staticmethod(lambda *parts:parts)
        self.assertEqual(rpc_request(ResetGroup(CID,('B-001','B-002')),Codec),
            ('rpc.api.SkillTree/ResetNode',((1,CID),(2,'B-001'),(2,'B-002'))))
        for nodes in ((),('S-001',),('B-001','B-001')):
            with self.assertRaises(ValueError):
                rpc_request(ResetGroup(CID,nodes),Codec)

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
