"""Offline regression tests for inferred node paths and opt-in bridge planning."""
import copy
import unittest

from board_paths import _graph, _route, suggest_bridges, describe_path_gap, blocked_report
from board_checks import checked_plan, preflight
from board_batch import apply_nodes
from board_import import Change
from test_board_compare import fixture, CID


class FakeMeta:
    def __init__(self):
        self.map={'S-001':(0,0),'B-001':(1,0),'B-002':(2,0),
                  'B-003':(3,0),'G-001':(2,1)}
        self.data={'masterVersion':'test','levels':[(1,0)],
                   'conditions':{},'items':{},'pointIds':{}}
    def positions(self,cid):
        return self.map
    def node(self,cid,nid):
        return ([],1,'',0,[],'',[]) if nid in self.map else None
    def name(self,cid):
        return cid


def simple_case(nodes=('B-003',),released=('S-001',),cards=None):
    m=FakeMeta()
    p={'name':'test','characters':{'chr-00001':{
        'selectedNodeIds':list(nodes),'connectCards':cards or {'S-001':'card-test'}}}}
    d={'user':{'publicUserId':'test'},'userCardList':[],
       'userCharacterSkillTreeList':[{'characterId':'chr-00001',
        'releasedSkillTreeNodeGroupIds':list(released),
        'connectedSkillTreeNodeGroupIds':[],'connectedSkillTreeNodeCardIds':[]}],
       'userProfile':{'exp':100},'materials':{},'boardPoints':{},
       'masterVersion':'test'}
    return m,p,d


class PathTests(unittest.TestCase):
    def test_graph_uses_cardinal_not_diagonal_edges(self):
        pos={'S-001':(0,0),'B-001':(1,1)}
        self.assertEqual(_route(_graph(pos),{'S-001'},'B-001'),())
        pos['B-002']=(1,0)
        self.assertEqual(_route(_graph(pos),{'S-001','B-001'},'B-001'),
                         ('S-001','B-002','B-001'))

    def test_bridge_preview_does_not_mutate_source_preset(self):
        m,p,d=simple_case()
        before=copy.deepcopy(p)
        augmented,extras,unresolved=suggest_bridges(p,d,m)
        self.assertEqual(p,before)
        self.assertEqual(extras,{'chr-00001':('B-001','B-002')})
        self.assertEqual(set(augmented['characters']['chr-00001']['selectedNodeIds']),
                         {'B-001','B-002','B-003'})
        self.assertEqual(augmented['characters']['chr-00001']['connectCards'],
                         before['characters']['chr-00001']['connectCards'])
        self.assertEqual(unresolved,{})

    def test_retains_live_bridge_omitted_from_preset(self):
        m,p,d=simple_case(released=('S-001','B-001'))
        updated,extras,errors=suggest_bridges(p,d,m)
        self.assertEqual(extras['chr-00001'],('B-001','B-002'))
        self.assertEqual(errors,{})
        self.assertEqual(p['characters']['chr-00001']['selectedNodeIds'],['B-003'])

    def test_shares_bridges_and_no_duplicate_targets(self):
        m,p,d=simple_case(nodes=('B-003','G-001'))
        updated,extras,errors=suggest_bridges(p,d,m)
        self.assertEqual(errors,{})
        self.assertEqual(set(extras['chr-00001']),{'B-001','B-002'})
        self.assertEqual(len(updated['characters']['chr-00001']['selectedNodeIds']),4)

    def test_bridge_planner_includes_intermediate_connector_socket(self):
        from board_import import desired_nodes
        m,p,d=simple_case(nodes=('R-001',))
        m.map['S-002']=(4,0)
        m.map['R-001']=(5,0)
        augmented,extras,unresolved=suggest_bridges(p,d,m)
        self.assertEqual(unresolved,{})
        self.assertIn('S-002',extras['chr-00001'])
        self.assertIn('S-002',desired_nodes(augmented['characters']['chr-00001']))
        # Explicit JSON connector socket is not an extra node; only its
        # previously omitted intermediate neighbours are proposed as extras.
        p['characters']['chr-00001']['connectCards']['S-002']='card-test'
        augmented,extras,unresolved=suggest_bridges(p,d,m)
        self.assertEqual(unresolved,{})
        self.assertNotIn('S-002',extras['chr-00001'])
        self.assertIn('S-002',desired_nodes(augmented['characters']['chr-00001']))

    def test_missing_metadata_is_reported_without_guessing(self):
        m,p,d=simple_case(nodes=('B-009',))
        updated,extras,errors=suggest_bridges(p,d,m)
        self.assertEqual(extras,{})
        self.assertIn('chr-00001',errors)
        self.assertEqual(updated,p)

    def test_path_gap_report_shows_missing_nodes(self):
        m,p,d=simple_case()
        change=checked_plan(p,d,m,'us')[0][0]
        self.assertEqual(change.issue,'Unlock requires a connected neighboring node')
        hint=describe_path_gap(p,d,m,'chr-00001','B-003')
        self.assertIn('B-001',hint)
        self.assertIn('B-002',hint)
        rows,count=blocked_report(p,d,m,[change])
        self.assertEqual(count['missing_path'],1)
        self.assertIn('B-001',rows[0])

    def test_real_metadata_bridge_plan_can_finish_batch(self):
        m,p,d=fixture()
        p['characters'][CID]['selectedNodeIds']=['B-003']
        d['materials']={key:100000 for key in m.data['items']}
        d['boardPoints']={m.data['pointIds'][CID]:1000}
        d['userProfile']['exp']=max(x[1] for x in m.data['levels'])
        augmented,extras,errors=suggest_bridges(p,d,m)
        self.assertEqual(errors,{})
        self.assertEqual(set(extras[CID]),{'B-001','B-002'})
        state=copy.deepcopy(d)
        calls=[]
        def modify(change):
            calls.append(change)
            nodes=state['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']
            for node in change.nodes:
                if change.kind=='release':nodes.append(node)
                else:nodes.remove(node)
        approved=checked_plan(augmented,d,m,'us')[0]
        result=apply_nodes(augmented,d,m,'us','test',approved,lambda:copy.deepcopy(state),modify,batch_size=1)
        self.assertFalse(result.uncertain,result.reason)
        self.assertEqual([n for group in calls for n in group.nodes],['B-002','B-003'])
        self.assertEqual(result.applied,2)
        self.assertEqual(set(state['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']),
                         {'S-001','B-001','B-002','B-003'})

    def test_hard_blocker_not_hidden_by_grid_gap(self):
        m,p,d=fixture()
        d['materials']={}
        change=Change(CID,'B-005','Locked','Unlocked',kind='release')
        issue=preflight(change,m,d,'us').issue
        self.assertIn('Insufficient',issue)
        self.assertNotIn('neighboring',issue)
        d['masterVersion']='stale'
        self.assertIn('version',preflight(change,m,d,'us').issue)


if __name__=='__main__':
    unittest.main()
