import copy
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from board_import import Change, NodeBatch, verify_batch, plan, ResetGroup, rpc_request
from board_checks import checked_plan
from board_batch import apply_nodes, reset_plan, reset_all_nodes, manual_actions, ManualNode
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
            for node in c.nodes:
                if c.kind=='release':nodes.append(node)
                else:nodes.remove(node)
            if mutator:mutator(state)
        approved=checked_plan(p,d,m,'us')[0]
        result=apply_nodes(p,d,m,'us','test',approved,lambda:copy.deepcopy(state),modify,cancelled,batch_size=1)
        return result,calls
    def test_unlock_chain(self):
        m,p,d=self.setup_case()
        result,calls=self.run_batch(m,p,d)
        self.assertEqual([n for c in calls for n in c.nodes],['B-002','B-003'])
        self.assertEqual(result.applied,2)
        self.assertFalse(result.uncertain)
    def test_reset_chain(self):
        m,p,d=self.setup_case()
        d['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']+=['B-002','B-003']
        p['characters'][CID]['selectedNodeIds']=['B-001']
        result,calls=self.run_batch(m,p,d)
        self.assertEqual([n for c in calls for n in c.nodes],['B-003','B-002'])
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
    def test_connector_maps_ignored_and_occupied_node_reset_planned(self):
        m,p,d=self.setup_case()
        board=d['userCharacterSkillTreeList'][0]
        board['releasedSkillTreeNodeGroupIds'].append('S-002')
        board['connectedSkillTreeNodeGroupIds'].append('S-002')
        board['connectedSkillTreeNodeCardIds'].append(B)
        changes=plan(p,d)[0]
        self.assertEqual({(c.socket,c.kind) for c in changes},
                         {('B-002','release'),('B-003','release'),('S-002','reset')})
        self.assertTrue(next(c for c in checked_plan(p,d,m,'us',server_check=True)[0]
                             if c.socket=='S-002').ready)
        p['characters'][CID]['connectCards']={'S-002':B}
        protected=plan(p,d)[0]
        self.assertEqual({(c.socket,c.kind) for c in protected},
                         {('B-002','release'),('B-003','release')})
        self.assertFalse(any(c.kind=='connect' for c in protected))

    def test_insufficient_balance(self):
        m,p,d=self.setup_case()
        d['materials']={}
        result,calls=self.run_batch(m,p,d)
        self.assertFalse(result.uncertain);self.assertEqual(calls,[])
        self.assertIn('Insufficient',result.reason)

class NativeBatchTests(unittest.TestCase):
    def setup_case(self):
        m,p,d=fixture()
        p['characters'][CID]['selectedNodeIds']=['B-001','B-002','B-003']
        d['materials']={k:100000 for k in m.data['items']}
        d['boardPoints']={m.data['pointIds'][CID]:1000}
        d['userProfile']['exp']=max(x[1] for x in m.data['levels'])
        return m,p,d

    def execute(self,m,p,d,*,batch_size=10,mutator=None,cancelled=lambda:False,
                server_check=False,stop_after_first=False):
        state=copy.deepcopy(d)
        calls=[]
        def modify(batch):
            calls.append(batch)
            board=next(b for b in state['userCharacterSkillTreeList']
                       if b['characterId']==batch.character)
            for node in batch.nodes:
                if batch.kind=='release':
                    board['releasedSkillTreeNodeGroupIds'].append(node)
                    row=m.node(batch.character,node)
                    if state.get('materials') is not None:
                        for item,qty in row[4]:
                            state['materials'][item]-=int(qty)
                    if state.get('boardPoints') is not None and row[3]:
                        pid=m.data['pointIds'][batch.character]
                        state['boardPoints'][pid]-=int(row[3])
                else:
                    board['releasedSkillTreeNodeGroupIds'].remove(node)
                    if node in board['connectedSkillTreeNodeGroupIds']:
                        index=board['connectedSkillTreeNodeGroupIds'].index(node)
                        board['connectedSkillTreeNodeGroupIds'].pop(index)
                        board['connectedSkillTreeNodeCardIds'].pop(index)
            if mutator:mutator(state)
        approved=checked_plan(p,d,m,'us',server_check=server_check)[0]
        result=apply_nodes(p,d,m,'us','test',approved,lambda:copy.deepcopy(state),
                           modify,lambda:cancelled() or (stop_after_first and bool(calls)),
                           server_check=server_check,batch_size=batch_size)
        return result,calls,state

    def test_native_unlock_batch(self):
        m,p,d=self.setup_case()
        result,calls,state=self.execute(m,p,d)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(result.applied,2)
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0],NodeBatch(CID,'release',('B-002','B-003')))
        self.assertEqual(set(state['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']),
                         {'S-001','B-001','B-002','B-003'})

    def test_native_reset_batch_leaf_first(self):
        m,p,d=self.setup_case()
        d['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']+=['B-002','B-003']
        p['characters'][CID]['selectedNodeIds']=['B-001']
        result,calls,_=self.execute(m,p,d)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(calls,[NodeBatch(CID,'reset',('B-003','B-002'))])

    def test_maximum_per_rpc_and_cancel_between_bounded_batches(self):
        m,p,d=self.setup_case()
        p['characters'][CID]['selectedNodeIds']=[
            'B-001','B-002','B-003','B-004','B-005','B-006','B-007','B-008']
        result,calls,_=self.execute(m,p,d,batch_size=3)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(result.applied,7)
        self.assertGreaterEqual(len(calls),3)
        self.assertTrue(all(1<=len(b.nodes)<=3 for b in calls))
        result,calls,_=self.execute(m,p,d,batch_size=2,stop_after_first=True)
        self.assertFalse(result.uncertain)
        self.assertEqual(len(calls),1)
        self.assertEqual(result.applied,len(calls[0].nodes))

    def test_budget_not_oversubscribed_inside_batch(self):
        m,p,d=self.setup_case()
        d['materials']['item-skill_tree_card-1']=25
        result,calls,_=self.execute(m,p,d,batch_size=10)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(result.applied,1)
        self.assertEqual(calls,[NodeBatch(CID,'release',('B-002',))])
        self.assertIn('Insufficient',result.reason)

    def test_uncertain_paths_never_sent_during_apply_all(self):
        m,p,d=self.setup_case()
        p['characters'][CID]['selectedNodeIds']=['B-001','B-005','B-006']
        result,calls,_=self.execute(m,p,d,server_check=True)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(calls,[])
        self.assertEqual(result.applied,0)
        self.assertIn('disconnected unlocks',result.reason)

    def test_failed_batch_stops_without_auto_retry(self):
        m,p,d=self.setup_case()
        def damage(state):
            state['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds'].append('R-001')
        result,calls,_=self.execute(m,p,d,mutator=damage)
        self.assertTrue(result.uncertain)
        self.assertEqual(result.applied,0)
        self.assertEqual(len(calls),1)
        self.assertIn('No automatic retry',result.reason)

    def test_batch_rpc_payload_and_validation(self):
        class Codec:
            string_field=staticmethod(lambda number,val:(number,val))
            message=staticmethod(lambda *parts:parts)
        group=NodeBatch(CID,'release',('B-002','B-003'))
        self.assertEqual(rpc_request(group,Codec),
                         ('rpc.api.SkillTree/ReleaseNode',((1,CID),(2,'B-002'),(2,'B-003'))))
        self.assertEqual(rpc_request(NodeBatch(CID,'reset',('B-003','B-002')),Codec)[0],
                         'rpc.api.SkillTree/ResetNode')
        for bad in (NodeBatch(CID,'release',()),NodeBatch(CID,'release',('S-001',)),
                    NodeBatch(CID,'release',('B-002','B-002')),
                    NodeBatch(CID,'connect',('B-002',)),
                    NodeBatch(CID,'release',tuple('B-%03d'%n for n in range(1,22)))):
            with self.assertRaises(ValueError):
                rpc_request(bad,Codec)
        m,p,d=self.setup_case()
        with self.assertRaises(ValueError):
            apply_nodes(p,d,m,'us','test',[],lambda:d,lambda _:None,batch_size=0)

    def test_verify_batch_detects_card_or_board_collateral(self):
        m,p,d=self.setup_case()
        after=copy.deepcopy(d)
        after['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']+=['B-002','B-003']
        batch=NodeBatch(CID,'release',('B-002','B-003'))
        self.assertEqual(verify_batch(batch,d,after),(True,[]))
        after['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeCardIds'][0]='card-evil'
        self.assertFalse(verify_batch(batch,d,after)[0])

class GreenCubeResetFirstTests(unittest.TestCase):
    """Only preset-approved green resets may replenish the shared Green Cubes."""

    def setup_case(self,*,cubes=0,two_targets=False):
        from board_batch import GREEN_CUBE_ID
        m,p,d=fixture()
        cid='chr-00031'
        chain=['G-001','G-002','G-005','G-006','G-007','G-008']
        wanted=['G-009','G-010'] if two_targets else ['G-009']
        unwanted='G-011' if two_targets else 'G-010'
        p={'name':'green-budget','characters':{
            cid:{'selectedNodeIds':chain+wanted,'connectCards':{}}}}
        d['userProfile']['exp']=next(exp for level,exp in m.data['levels']
                                    if level==30)
        d['userCharacterSkillTreeList'][0]['characterId']=cid
        d['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']=[
            'S-001',*chain,unwanted]
        d['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeGroupIds']=[]
        d['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeCardIds']=[]
        d['materials']={GREEN_CUBE_ID:cubes,
                        'item-skill_tree_allmember-2':1000}
        d['boardPoints']={m.data['pointIds'][cid]:1000}
        return m,p,d,cid,unwanted

    def execute(self,m,p,d,*,refund=None,batch_size=10):
        from board_batch import GREEN_CUBE_ID
        state=copy.deepcopy(d)
        sent=[]
        reports=[]
        def modify(batch):
            sent.append(batch)
            board=state['userCharacterSkillTreeList'][0]
            for node in batch.nodes:
                master=m.node(batch.character,node)
                if batch.kind=='reset':
                    board['releasedSkillTreeNodeGroupIds'].remove(node)
                    if refund is not None:
                        state['materials'][GREEN_CUBE_ID]+=refund
                else:
                    board['releasedSkillTreeNodeGroupIds'].append(node)
                    for rid,qty in master[4]:
                        state['materials'][rid]-=int(qty)
                    state['boardPoints'][m.data['pointIds'][batch.character]]-=master[3]
        approved=checked_plan(p,d,m,'us')[0]
        result=apply_nodes(
            p,d,m,'us','test',approved,
            lambda:copy.deepcopy(state),modify,batch_size=batch_size,
            manual_progress=reports.append)
        return result,sent,state,reports

    def test_reset_first_and_confirm_live_refund_before_green_unlock(self):
        from board_batch import GREEN_CUBE_ID,green_cube_budget
        m,p,d,cid,unwanted=self.setup_case()
        self.assertEqual(green_cube_budget(
            m,d,checked_plan(p,d,m,'us')[0]),(0,80))
        result,sent,state,reports=self.execute(m,p,d,refund=80)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(sent,[
            NodeBatch(cid,'reset',(unwanted,)),
            NodeBatch(cid,'release',('G-009',))])
        self.assertEqual(result.applied,2)
        self.assertEqual(result.total,2)
        self.assertEqual(state['materials'][GREEN_CUBE_ID],0)
        self.assertIn('Green Cube shortage',reports[0])
        self.assertIn('80 (was 0)',reports[1])

    def test_partial_refund_still_blocks_green_unlock(self):
        from board_batch import GREEN_CUBE_ID
        m,p,d,cid,unwanted=self.setup_case()
        result,sent,state,reports=self.execute(m,p,d,refund=40)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(sent,[NodeBatch(cid,'reset',(unwanted,))])
        self.assertEqual(result.applied,1)
        self.assertEqual(state['materials'][GREEN_CUBE_ID],40)
        self.assertTrue(any(row.node=='G-009' and
                            'Insufficient Green Cube' in row.reason
                            for row in result.manual_nodes))

    def test_no_refund_is_never_assumed(self):
        from board_batch import GREEN_CUBE_ID
        m,p,d,cid,unwanted=self.setup_case()
        result,sent,state,reports=self.execute(m,p,d,refund=None)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(sent,[NodeBatch(cid,'reset',(unwanted,))])
        self.assertEqual(state['materials'][GREEN_CUBE_ID],0)
        self.assertTrue(any(row.node=='G-009' for row in result.manual_nodes))
        self.assertIn('0 (was 0)',reports[1])

    def test_when_green_cubes_already_sufficient_unlock_before_reset(self):
        m,p,d,cid,unwanted=self.setup_case(cubes=80)
        result,sent,_,reports=self.execute(m,p,d,refund=80)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(sent,[
            NodeBatch(cid,'release',('G-009',)),
            NodeBatch(cid,'reset',(unwanted,))])
        self.assertEqual(result.applied,2)
        self.assertFalse(any('Green Cube shortage' in msg for msg in reports))

    def test_total_cost_shortfall_resets_before_individually_affordable_nodes(self):
        from board_batch import green_cube_budget
        m,p,d,cid,unwanted=self.setup_case(cubes=100,two_targets=True)
        self.assertEqual(green_cube_budget(
            m,d,checked_plan(p,d,m,'us')[0]),(100,160))
        result,sent,_,reports=self.execute(m,p,d,refund=200)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(sent[0],NodeBatch(cid,'reset',(unwanted,)))
        self.assertEqual(
            {node for batch in sent[1:] for node in batch.nodes},
            {'G-009','G-010'})
        self.assertEqual(result.applied,3)
        self.assertEqual(result.total,3)

    def test_never_resets_nodes_unless_json_requests_removal(self):
        from board_batch import GREEN_CUBE_ID
        m,p,d,cid,unwanted=self.setup_case()
        # Include the already-owned G-010 in the desired preset.
        p['characters'][cid]['selectedNodeIds'].append(unwanted)
        result,sent,state,_=self.execute(m,p,d,refund=80)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(sent,[])
        self.assertEqual(result.applied,0)
        self.assertEqual(state['materials'][GREEN_CUBE_ID],0)
        self.assertTrue(any(row.node=='G-009' for row in result.manual_nodes))


class ConnectedRouteBatchTests(unittest.TestCase):
    def setup_case(self):
        m,p,d=fixture()
        p['characters'][CID]['selectedNodeIds']=['B-001','B-002','B-003']
        d['materials']={k:100000 for k in m.data['items']}
        d['boardPoints']={m.data['pointIds'][CID]:1000}
        d['userProfile']['exp']=max(x[1] for x in m.data['levels'])
        return m,p,d

    def execute(self,m,p,d,*,batch_size=10,mutator=None):
        state=copy.deepcopy(d)
        calls=[]
        def modify(batch):
            calls.append(batch)
            board=state['userCharacterSkillTreeList'][0]
            for node in batch.nodes:
                if batch.kind=='release':
                    board['releasedSkillTreeNodeGroupIds'].append(node)
                else:
                    board['releasedSkillTreeNodeGroupIds'].remove(node)
            if mutator:
                mutator(state)
        approved=checked_plan(p,d,m,'us')[0]
        result=apply_nodes(p,d,m,'us','test',approved,lambda:copy.deepcopy(state),
                           modify,auto_routes=True,batch_size=batch_size)
        return result,calls,state

    def test_explicit_connected_route_in_one_release_rpc(self):
        m,p,d=self.setup_case()
        result,calls,state=self.execute(m,p,d)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(calls,[NodeBatch(CID,'release',('B-002','B-003'))])
        self.assertEqual(result.applied,2)
        self.assertEqual(result.total,2)
        self.assertEqual(set(state['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']),
                         {'S-001','B-001','B-002','B-003'})

    def test_batch_size_limits_path(self):
        m,p,d=self.setup_case()
        p['characters'][CID]['selectedNodeIds']=[
            'B-001','B-002','B-003','B-004','B-005','B-006','B-007']
        result,calls,_=self.execute(m,p,d,batch_size=2)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(result.applied,6)
        self.assertGreaterEqual(len(calls),3)
        self.assertTrue(all(1<=len(b.nodes)<=2 for b in calls))

    def test_never_purchases_unapproved_intermediate_nodes(self):
        m,p,d=self.setup_case()
        p['characters'][CID]['selectedNodeIds']=['B-001','B-003']
        before=copy.deepcopy(p)
        result,calls,_=self.execute(m,p,d)
        self.assertFalse(result.uncertain)
        self.assertEqual(calls,[])
        self.assertEqual(result.applied,0)
        self.assertIn('remaining',result.reason)
        self.assertEqual(p,before)

    def test_write_rejection_reports_stage_and_target_without_retry(self):
        m,p,d=self.setup_case()
        calls=[]
        def modify(batch):
            calls.append(batch)
            raise RuntimeError('failure with private opaque token value')
        approved=checked_plan(p,d,m,'us')[0]
        result=apply_nodes(p,d,m,'us','test',approved,lambda:copy.deepcopy(d),
                           modify,auto_routes=True)
        self.assertTrue(result.uncertain)
        self.assertEqual(len(calls),1)
        self.assertEqual(result.applied,0)
        self.assertIn('RPC write failed',result.reason)
        self.assertIn('B-002',result.reason)
        self.assertIn('RuntimeError',result.reason)
        self.assertNotIn('private opaque',result.reason)

    def test_failed_followup_read_distinguished_from_write_failure(self):
        m,p,d=self.setup_case()
        calls=[]
        reads=0
        def read():
            nonlocal reads
            reads+=1
            if reads>=2:raise TimeoutError('request timed out with sensitive data')
            return copy.deepcopy(d)
        def modify(batch):calls.append(batch)
        approved=checked_plan(p,d,m,'us')[0]
        result=apply_nodes(p,d,m,'us','test',approved,read,modify,
                           auto_routes=True)
        self.assertTrue(result.uncertain)
        self.assertEqual(len(calls),1)
        self.assertIn('verification read failed',result.reason)
        self.assertIn('TimeoutError',result.reason)
        self.assertNotIn('sensitive data',result.reason)

    def test_unrelated_node_addition_stops_without_retry(self):
        m,p,d=self.setup_case()
        def damage(state):
            state['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds'].append('R-001')
        result,calls,_=self.execute(m,p,d,mutator=damage)
        self.assertTrue(result.uncertain)
        self.assertEqual(result.applied,0)
        self.assertEqual(len(calls),1)
        self.assertIn('Unexpected live board',result.reason)



class MissingConnectorPathTests(unittest.TestCase):
    def luna_case(self):
        from board_metadata import Metadata
        m=Metadata()
        luna='chr-00028'
        path=['Y-%03d'%n for n in range(1,9)]
        p={'name':'luna-path','characters':{
            luna:{'selectedNodeIds':path+['Y-009'],'connectCards':{}}}}
        d={'user':{'publicUserId':'test'},'userProfile':{'exp':10**10},
            'userCardList':[],
            'userCharacterSkillTreeList':[{
                'characterId':luna,'releasedSkillTreeNodeGroupIds':['S-001']+path,
                'connectedSkillTreeNodeGroupIds':[],
                'connectedSkillTreeNodeCardIds':[]}],
            'materials':{k:100000 for k in m.data['items']},
            'boardPoints':{m.data['pointIds'][luna]:1000},
            'masterVersion':m.data['masterVersion']}
        return m,p,d,luna

    def test_missing_luna_s004_hard_blocks_y009_even_with_override(self):
        from board_paths import required_locked_socket,blocked_report
        from board_checks import preflight
        m,p,d,luna=self.luna_case()
        self.assertEqual(required_locked_socket(d,m,luna,'Y-009'),'S-004')
        target=Change(luna,'Y-009','Locked','Unlocked',kind='release')
        issue=preflight(target,m,d,'us',server_check=True).issue
        self.assertIn('connector socket S-004',issue)
        rows,count=blocked_report(p,d,m,[preflight(target,m,d,'us')])
        self.assertEqual(count['missing_path'],1)
        self.assertIn('S-004',rows[0])
        self.assertIn('unlock it manually in game',rows[0])

    def test_batch_does_not_send_disconnected_y009_even_if_server_check_enabled(self):
        from board_checks import checked_plan
        m,p,d,luna=self.luna_case()
        approved=checked_plan(p,d,m,'us',server_check=True)[0]
        self.assertEqual(len(approved),1)
        writes=[]
        result=apply_nodes(p,d,m,'us','test',approved,lambda:copy.deepcopy(d),
                           lambda batch:writes.append(batch),
                           server_check=True,batch_size=10,auto_routes=True)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(result.applied,0)
        self.assertEqual(writes,[])
        self.assertIn('connector socket S-004',result.reason)

    def test_missing_empty_socket_is_reported_not_sent_as_release_rpc(self):
        from board_paths import suggest_required_socket_unlocks
        from board_checks import checked_plan, preflight
        m,p,d,luna=self.luna_case()
        original=copy.deepcopy(p)
        augmented,required=suggest_required_socket_unlocks(p,d,m)
        self.assertEqual(p,original)
        self.assertEqual(augmented,p)
        self.assertEqual(required,{luna:('S-004',)})
        self.assertNotIn('S-004',augmented['characters'][luna]['selectedNodeIds'])

        # Even if the JSON explicitly targets the socket, its wire operation
        # is NOT assumed to be ReleaseNode just because proto accepts strings.
        explicit=Change(luna,'S-004','Locked','Unlocked',kind='release')
        for override in (False,True):
            issue=preflight(explicit,m,d,'us',server_check=override).issue
            self.assertIn('in-game action',issue)
            p2=copy.deepcopy(p)
            p2['characters'][luna]['selectedNodeIds'].append('S-004')
            approved=checked_plan(p2,d,m,'us',server_check=override)[0]
            sent=[]
            result=apply_nodes(p2,d,m,'us','test',approved,lambda:copy.deepcopy(d),
                               lambda batch:sent.append(batch),
                               server_check=override,batch_size=20,auto_routes=True)
            self.assertFalse(result.uncertain,result.reason)
            self.assertEqual(result.applied,0)
            self.assertEqual(sent,[])

    def test_automatic_socket_planner_skips_equipped_or_unlocked_socket(self):
        from board_paths import suggest_required_socket_unlocks
        m,p,d,luna=self.luna_case()
        for mode in ('released','equipped'):
            state=copy.deepcopy(d)
            board=state['userCharacterSkillTreeList'][0]
            if mode=='released':
                board['releasedSkillTreeNodeGroupIds'].append('S-004')
            else:
                board['connectedSkillTreeNodeGroupIds'].append('S-004')
                board['connectedSkillTreeNodeCardIds'].append('card-example')
            augmented,auto=suggest_required_socket_unlocks(p,state,m)
            self.assertEqual(auto,{})
            self.assertIn('S-004',augmented['characters'][luna]['selectedNodeIds'])
            self.assertEqual(p['characters'][luna]['selectedNodeIds'],
                             ['Y-%03d'%n for n in range(1,10)])

    def test_manual_socket_activation_then_compare_unblocks_dependent_node(self):
        from board_paths import suggest_required_socket_unlocks
        from board_checks import checked_plan, preflight
        m,p,d,luna=self.luna_case()
        augmented,required=suggest_required_socket_unlocks(p,d,m)
        self.assertEqual(required,{luna:('S-004',)})
        self.assertEqual(augmented,p)
        self.assertIn('connector socket S-004',
                      preflight(Change(luna,'Y-009','Locked','Unlocked',kind='release'),
                                m,d,'us').issue)
        # Simulate the in-game UI activating the empty connector socket;
        # the user's next Compare with game sees it in the released list.
        refreshed=copy.deepcopy(d)
        refreshed['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds'].append('S-004')
        session,missing=suggest_required_socket_unlocks(p,refreshed,m)
        self.assertEqual(missing,{})
        self.assertIn('S-004',session['characters'][luna]['selectedNodeIds'])
        changes=checked_plan(session,refreshed,m,'us')[0]
        self.assertEqual([(x.socket,x.kind) for x in changes],
                         [('Y-009','release')])
        self.assertTrue(changes[0].ready)
        state=copy.deepcopy(refreshed)
        sent=[]
        def modify(batch):
            sent.append(batch)
            state['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds'].extend(batch.nodes)
        result=apply_nodes(session,refreshed,m,'us','test',changes,
                           lambda:copy.deepcopy(state),modify,
                           batch_size=10,auto_routes=True)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(result.applied,1)
        self.assertEqual(sent,[NodeBatch(luna,'release',('Y-009',))])

    def test_blocked_luna_allows_unrelated_member_resets(self):
        from board_checks import checked_plan
        m,p,d,luna=self.luna_case()
        other='chr-00001'
        p['characters'][other]={'selectedNodeIds':[], 'connectCards':{}}
        d['userCharacterSkillTreeList'].append({
            'characterId':other,
            'releasedSkillTreeNodeGroupIds':['S-001','B-001'],
            'connectedSkillTreeNodeGroupIds':[],
            'connectedSkillTreeNodeCardIds':[]})
        approved=checked_plan(p,d,m,'us',server_check=True)[0]
        self.assertTrue(any(x.kind=='reset' for x in approved))
        state=copy.deepcopy(d)
        writes=[]
        def modify(batch):
            writes.append(batch)
            board=next(b for b in state['userCharacterSkillTreeList']
                       if b['characterId']==batch.character)
            board['releasedSkillTreeNodeGroupIds']=[
                n for n in board['releasedSkillTreeNodeGroupIds']
                if n not in batch.nodes
            ]
        result=apply_nodes(p,d,m,'us','test',approved,
                           lambda:copy.deepcopy(state),modify,server_check=True)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(writes,[NodeBatch(other,'reset',('B-001',))])
        self.assertEqual(result.applied,1)
        self.assertTrue(any(row.node=='Y-009' for row in result.manual_nodes))
        self.assertTrue(any(row.node=='S-004' for row in result.manual_nodes))


class SkipUnsupportedBatchTests(unittest.TestCase):
    def test_manual_action_report_includes_every_node_without_page_limit(self):
        m,p,d=fixture()
        changes=[
            Change(CID,f'Y-{i:03d}','Locked','Unlocked',
                   issue='Unsupported node requirement',kind='release')
            for i in range(1,152)
        ]
        rows=manual_actions(p,d,m,changes)
        self.assertEqual(len(rows),151)
        self.assertEqual({row.node for row in rows},
                         {f'Y-{i:03d}' for i in range(1,152)})
        self.assertTrue(all('Unsupported' in row.reason for row in rows))

    def test_blocked_branch_skips_but_valid_other_member_unlocks(self):
        m,p,d,luna=MissingConnectorPathTests().luna_case()
        other='chr-00001'
        p['characters'][other]={'selectedNodeIds':['B-001','B-002'],
                                'connectCards':{}}
        d['boardPoints'][m.data['pointIds'][other]]=1000
        d['userCharacterSkillTreeList'].append({
            'characterId':other,
            'releasedSkillTreeNodeGroupIds':['S-001','B-001'],
            'connectedSkillTreeNodeGroupIds':[],
            'connectedSkillTreeNodeCardIds':[],
        })
        state=copy.deepcopy(d)
        sent=[]
        def modify(batch):
            sent.append(batch)
            board=next(b for b in state['userCharacterSkillTreeList']
                       if b['characterId']==batch.character)
            board['releasedSkillTreeNodeGroupIds'].extend(batch.nodes)
        approved=checked_plan(p,d,m,'us')[0]
        result=apply_nodes(p,d,m,'us','test',approved,
                           lambda:copy.deepcopy(state),modify)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(sent,[NodeBatch(other,'release',('B-002',))])
        self.assertEqual(result.applied,1)
        self.assertEqual(result.total,2)
        by_node={(row.character,row.node):row for row in result.manual_nodes}
        self.assertIn((luna,'Y-009'),by_node)
        self.assertIn((luna,'S-004'),by_node)
        self.assertIn('connector socket S-004',by_node[(luna,'Y-009')].reason)

    def test_rejected_group_is_split_and_only_bad_single_is_skipped(self):
        m,p,d=NativeBatchTests().setup_case()
        state=copy.deepcopy(d)
        calls=[]
        notices=[]
        def modify(batch):
            calls.append(batch)
            if len(batch.nodes)>1 or batch.nodes==('B-003',):
                raise RuntimeError('GameError (HTTP 200, gRPC 3), secret payload')
            board=state['userCharacterSkillTreeList'][0]
            board['releasedSkillTreeNodeGroupIds'].extend(batch.nodes)
        approved=checked_plan(p,d,m,'us')[0]
        result=apply_nodes(p,d,m,'us','test',approved,
                           lambda:copy.deepcopy(state),modify,
                           batch_size=10,manual_progress=notices.append)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(calls,[
            NodeBatch(CID,'release',('B-002','B-003')),
            NodeBatch(CID,'release',('B-002',)),
            NodeBatch(CID,'release',('B-003',)),
        ])
        self.assertEqual(result.applied,1)
        self.assertEqual(result.total,2)
        self.assertEqual([(row.node,row.operation) for row in result.manual_nodes],
                         [('B-003','Unlock')])
        self.assertIn('gRPC 3',result.manual_nodes[0].reason)
        self.assertEqual(len(notices),2)
        self.assertNotIn('secret payload',result.reason)

    def test_rejected_write_with_changed_state_must_stop(self):
        m,p,d=NativeBatchTests().setup_case()
        state=copy.deepcopy(d)
        calls=[]
        def modify(batch):
            calls.append(batch)
            state['userCharacterSkillTreeList'][0][
                'releasedSkillTreeNodeGroupIds'].append('R-001')
            raise RuntimeError('GameError (HTTP 200, gRPC 3)')
        approved=checked_plan(p,d,m,'us')[0]
        result=apply_nodes(p,d,m,'us','test',approved,
                           lambda:copy.deepcopy(state),modify)
        self.assertTrue(result.uncertain)
        self.assertEqual(len(calls),1)
        self.assertIn('could not be confirmed unchanged',result.reason)

    def test_rejected_write_that_spends_materials_must_stop(self):
        m,p,d=NativeBatchTests().setup_case()
        state=copy.deepcopy(d)
        def modify(batch):
            state['materials']['item-skill_tree_card-1']-=1
            raise RuntimeError('GameError (HTTP 200, gRPC 3)')
        approved=checked_plan(p,d,m,'us')[0]
        result=apply_nodes(p,d,m,'us','test',approved,
                           lambda:copy.deepcopy(state),modify)
        self.assertTrue(result.uncertain)
        self.assertEqual(result.applied,0)

    def test_same_member_reset_deferred_when_unlock_is_blocked(self):
        m,p,d,luna=MissingConnectorPathTests().luna_case()
        d['userCharacterSkillTreeList'][0][
            'releasedSkillTreeNodeGroupIds'].append('B-001')
        approved=checked_plan(p,d,m,'us')[0]
        sent=[]
        result=apply_nodes(p,d,m,'us','test',approved,
                           lambda:copy.deepcopy(d),lambda batch:sent.append(batch))
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(sent,[])
        self.assertTrue(any(
            row.node=='B-001' and 'Reset deferred' in row.reason
            for row in result.manual_nodes
        ))


class ManualConnectorNoticeTests(unittest.TestCase):
    def test_notice_names_every_missing_member_and_socket(self):
        from uploader import App
        from board_metadata import Metadata
        app=object.__new__(App)
        app.meta=Metadata()
        notice=app.manual_connector_message({
            'chr-00028':('S-004',),
            'chr-00035':('S-002','S-004')
        })
        self.assertIn('Himemori Luna (chr-00028): S-004',notice)
        self.assertIn('La+ Darknesss (chr-00035): S-002, S-004',notice)
        self.assertIn('MANUALLY',notice)
        self.assertIn('Compare with game',notice)
        self.assertEqual(app.manual_connector_message({}),'')

    def test_connector_notice_when_socket_is_explicit_in_json(self):
        from uploader import App
        from board_paths import suggest_required_socket_unlocks
        from board_metadata import Metadata
        m,p,d,luna=MissingConnectorPathTests().luna_case()
        p['characters'][luna]['selectedNodeIds'].append('S-004')
        changes=checked_plan(p,d,m,'us')[0]
        app=object.__new__(App)
        app.meta=m
        missing=app.blocked_connector_map(changes)
        self.assertEqual(missing,{luna:('S-004',)})
        self.assertIn('MANUALLY',app.manual_connector_message(missing))
        self.assertIn('S-004',app.manual_connector_message(missing))

    def test_failed_distant_node_experiment_is_removed(self):
        from inspect import signature
        from board_batch import apply_nodes
        from board_checks import preflight
        self.assertNotIn('later_node_probe',signature(apply_nodes).parameters)
        self.assertNotIn('remote_target',signature(preflight).parameters)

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
        self.assertEqual(blocked,{})
        self.assertIn('S-002',groups[0].nodes)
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

    def test_reset_can_detach_occupied_connector_without_connector_rpc(self):
        m,p,d=self.setup_case()
        b=d['userCharacterSkillTreeList'][0]
        b['releasedSkillTreeNodeGroupIds'].append('S-002')
        b['connectedSkillTreeNodeGroupIds'].append('S-002')
        b['connectedSkillTreeNodeCardIds'].append(B)
        groups,blocked=reset_plan(p,d,m,'us')
        self.assertEqual(blocked,{})
        self.assertIn('S-002',groups[0].nodes)
        state=copy.deepcopy(d)
        calls=[]
        def modify(group):
            calls.append(group)
            board=next(b for b in state['userCharacterSkillTreeList'] if b['characterId']==group.character)
            board['releasedSkillTreeNodeGroupIds']=[n for n in board['releasedSkillTreeNodeGroupIds'] if n not in group.nodes]
            if group.character==CID:
                index=board['connectedSkillTreeNodeGroupIds'].index('S-002')
                board['connectedSkillTreeNodeGroupIds'].pop(index)
                board['connectedSkillTreeNodeCardIds'].pop(index)
        result=reset_all_nodes(p,d,m,'us','test',groups,lambda:copy.deepcopy(state),modify)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(len(calls),2)
        self.assertEqual(result.applied,7)
        self.assertEqual(state['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeCardIds'],[A])
        # The card was detached by the simulated game reset; only remaining
        # non-root cards should be listed for manual removal.
        self.assertNotIn('connector(s) remain',result.reason)

    def test_reset_includes_equipped_unreleased_socket_and_detaches_card(self):
        m,p,d=self.setup_case()
        board=d['userCharacterSkillTreeList'][0]
        board['connectedSkillTreeNodeGroupIds'].append('S-002')
        board['connectedSkillTreeNodeCardIds'].append(B)
        # S-002 is equipped but absent from released node IDs.
        self.assertNotIn('S-002',board['releasedSkillTreeNodeGroupIds'])
        groups,blocked=reset_plan(p,d,m,'us')
        self.assertEqual(blocked,{})
        self.assertIn('S-002',groups[0].nodes)
        state=copy.deepcopy(d)
        calls=[]
        def modify(group):
            calls.append(group)
            row=next(b for b in state['userCharacterSkillTreeList']
                     if b['characterId']==group.character)
            row['releasedSkillTreeNodeGroupIds']=[
                n for n in row['releasedSkillTreeNodeGroupIds'] if n not in group.nodes]
            for socket in group.nodes:
                if socket in row['connectedSkillTreeNodeGroupIds']:
                    index=row['connectedSkillTreeNodeGroupIds'].index(socket)
                    row['connectedSkillTreeNodeGroupIds'].pop(index)
                    row['connectedSkillTreeNodeCardIds'].pop(index)
        result=reset_all_nodes(p,d,m,'us','test',groups,lambda:copy.deepcopy(state),modify)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual(result.applied,7)
        self.assertEqual(len(calls),2)
        self.assertEqual(state['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeGroupIds'],['S-001'])
        self.assertEqual(state['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeCardIds'],[A])
        self.assertNotIn('non-root connector(s) remain',result.reason)

    def test_reset_refuses_to_verify_socket_if_card_remains(self):
        m,p,d=self.setup_case()
        board=d['userCharacterSkillTreeList'][0]
        board['connectedSkillTreeNodeGroupIds'].append('S-002')
        board['connectedSkillTreeNodeCardIds'].append(B)
        groups,_=reset_plan(p,d,m,'us')
        self.assertIn('S-002',groups[0].nodes)
        state=copy.deepcopy(d)
        def modify(group):
            row=next(b for b in state['userCharacterSkillTreeList']
                     if b['characterId']==group.character)
            row['releasedSkillTreeNodeGroupIds']=[
                n for n in row['releasedSkillTreeNodeGroupIds'] if n not in group.nodes]
            # Deliberately leave S-002 equipped: verification must reject this.
        result=reset_all_nodes(p,d,m,'us','test',groups,lambda:copy.deepcopy(state),modify)
        self.assertTrue(result.uncertain)
        self.assertEqual(result.applied,0)
        self.assertIn('Unexpected reset result',result.reason)

    def test_reset_unrelated_card_removal_is_uncertain(self):
        m,p,d=self.setup_case()
        groups,_=reset_plan(p,d,m,'us')
        state=copy.deepcopy(d)
        def modify(group):
            board=state['userCharacterSkillTreeList'][0]
            board['releasedSkillTreeNodeGroupIds']=['S-001']
            board['connectedSkillTreeNodeGroupIds']=[]
            board['connectedSkillTreeNodeCardIds']=[]
        result=reset_all_nodes(p,d,m,'us','test',groups,lambda:copy.deepcopy(state),modify)
        self.assertTrue(result.uncertain)
        self.assertEqual(result.applied,0)

    def test_bulk_encoding(self):
        class Codec:
            string_field=staticmethod(lambda n,v:(n,v))
            message=staticmethod(lambda *parts:parts)
        self.assertEqual(rpc_request(ResetGroup(CID,('B-001','B-002')),Codec),
            ('rpc.api.SkillTree/ResetNode',((1,CID),(2,'B-001'),(2,'B-002'))))
        for nodes in ((),('S-001',),('B-001','B-001')):
            with self.assertRaises(ValueError):
                rpc_request(ResetGroup(CID,nodes),Codec)
        with self.assertRaises(ValueError):
            rpc_request(Change(CID,'S-002','','card-00012-4-cmmn-0000-00',kind='connect'),Codec)

class UpdateTests(unittest.TestCase):
    def manifest(self,blob=b'MZexample'):
        return {'format':'holoboard-windows-update-v1','version':'0.4.0',
            'sha256':hashlib.sha256(blob).hexdigest(),'size':len(blob),'file':'Holoboard-Viewer.exe'}
    def test_manifest(self):
        doc=self.manifest()
        feed='https://example.com/releases/update-manifest.json'
        info=parse_manifest(doc,feed)
        self.assertEqual(info['url'],'https://example.com/releases/Holoboard-Viewer.exe')
        self.assertIsNone(parse_manifest(doc,feed,'0.4.0'))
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
