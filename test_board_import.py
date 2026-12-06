import json,tempfile,unittest
from pathlib import Path
from board_import import load_profiles,plan,confirm_single
CID='chr-00001'
A='card-00012-5-uniq-0062-00'
B='card-00006-5-uniq-0007-00'
def fixture():
    p={'name':'test','characters':{CID:{'selectedNodeIds':['G-001'],'connectCards':{'S-001':B}}}}
    data={'user':{'publicUserId':'TEST'},'userCardList':[{'cardId':A},{'cardId':B}],'userCharacterSkillTreeList':[{'characterId':CID,'releasedSkillTreeNodeGroupIds':['G-001','S-001'],'connectedSkillTreeNodeGroupIds':['S-001'],'connectedSkillTreeNodeCardIds':[A]}]}
    return p,data
class Tests(unittest.TestCase):
    def test_import(self):
        p,_=fixture()
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/'profile.json';f.write_text(json.dumps({'format':'holodori-node-profiles','version':1,'profiles':[p]}))
            self.assertEqual(load_profiles(f),[p])
            f.write_text('{"format":"holodori-node-profiles","version":1,"version":2}')
            with self.assertRaises(ValueError):load_profiles(f)
    def test_diff_and_revalidation(self):
        p,d=fixture()
        self.assertEqual(plan(p,d),([],0,0))
        p['characters'][CID]['selectedNodeIds']=['G-002']
        changes,a,r=plan(p,d)
        self.assertEqual((a,r),(1,1))
        change=next(c for c in changes if c.kind=='release')
        self.assertEqual(confirm_single(p,d,'TEST',change),change)
        with self.assertRaises(ValueError):confirm_single(p,d,'OTHER',change)
        d['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds'].append('G-002')
        with self.assertRaises(ValueError):confirm_single(p,d,'TEST',change)
    def test_connector_alias_and_ownership_ignored(self):
        p,d=fixture();p['characters'][CID]['connectCards']['S-001']='card-unknown-alias'
        self.assertEqual(plan(p,d),([],0,0))
        d['userCardList']=[]
        self.assertEqual(plan(p,d),([],0,0))
    def test_known_summer_alias_is_not_a_node_target(self):
        from board_import import CARD_ALIASES
        for alias,actual in CARD_ALIASES.items():
            p,d=fixture();p['characters'][CID]['connectCards']['S-001']=alias
            d['userCardList'].append({'cardId':actual})
            d['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeCardIds']=[actual]
            self.assertEqual(plan(p,d),([],0,0))
            d['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeCardIds']=[A]
            self.assertEqual(plan(p,d),([],0,0))
    def test_omitted_connector_map_is_ignored(self):
        p,d=fixture();p['characters'][CID]['connectCards']={}
        self.assertEqual(plan(p,d),([],0,0))
        del p['characters'][CID]['connectCards']
        self.assertEqual(plan(p,d),([],0,0))
    def test_card_elsewhere_does_not_block_node_plan(self):
        p,d=fixture();d['userCharacterSkillTreeList'].append({'characterId':'chr-00002','releasedSkillTreeNodeGroupIds':[],'connectedSkillTreeNodeGroupIds':['S-001'],'connectedSkillTreeNodeCardIds':[B]})
        self.assertEqual(plan(p,d),([],0,0))
    def test_node_operations(self):
        p,d=fixture();p['characters'][CID]['selectedNodeIds']=['G-002']
        changes,a,r=plan(p,d);self.assertEqual((a,r),(1,1))
        nodes={c.kind:c for c in changes if c.kind!='connect'}
        self.assertEqual(nodes['release'].socket,'G-002');self.assertEqual(nodes['reset'].socket,'G-001')
        self.assertTrue(all(c.ready for c in nodes.values()))
        self.assertEqual(confirm_single(p,d,'TEST',nodes['reset']),nodes['reset'])
    def test_connector_map_unlocks_socket_node_but_never_places_card(self):
        from board_import import desired_nodes,rpc_request
        p,d=fixture()
        p['characters'][CID]['connectCards']['S-002']=B
        self.assertIn('S-002',desired_nodes(p['characters'][CID]))
        self.assertNotIn('S-001',desired_nodes(p['characters'][CID]))
        changes,a,r=plan(p,d)
        self.assertEqual((a,r),(1,0))
        self.assertEqual([(c.kind,c.socket) for c in changes],[('release','S-002')])
        self.assertNotIn('connect', {c.kind for c in changes})
        class Codec:
            string_field=staticmethod(lambda number,value:(number,value))
            message=staticmethod(lambda *parts:parts)
        self.assertEqual(rpc_request(changes[0],Codec),
                         ('rpc.api.SkillTree/ReleaseNode',((1,CID),(2,'S-002'))))
        p['characters'][CID]['selectedNodeIds'].append('S-002')
        self.assertEqual(plan(p,d)[0],changes)

    def test_occupied_socket_can_be_node_reset(self):
        p,d=fixture();board=d['userCharacterSkillTreeList'][0]
        board['releasedSkillTreeNodeGroupIds'].append('S-002')
        board['connectedSkillTreeNodeGroupIds'].append('S-002');board['connectedSkillTreeNodeCardIds'].append(B)
        changes,_,_=plan(p,d)
        reset=next(c for c in changes if c.kind=='reset')
        self.assertEqual(reset.socket,'S-002')
        self.assertTrue(reset.ready)
    def test_single_reset_of_occupied_unreleased_socket_detaches_card(self):
        import copy
        from board_import import verify_change
        p,d=fixture()
        board=d['userCharacterSkillTreeList'][0]
        board['connectedSkillTreeNodeGroupIds'].append('S-002')
        board['connectedSkillTreeNodeCardIds'].append(B)
        self.assertNotIn('S-002',board['releasedSkillTreeNodeGroupIds'])
        changes,adds,removes=plan(p,d)
        self.assertEqual((adds,removes),(0,1))
        reset=next(c for c in changes if c.kind=='reset' and c.socket=='S-002')
        self.assertTrue(reset.ready)
        updated=copy.deepcopy(d)
        row=updated['userCharacterSkillTreeList'][0]
        row['connectedSkillTreeNodeGroupIds'].remove('S-002')
        row['connectedSkillTreeNodeCardIds'].remove(B)
        self.assertEqual(verify_change(reset,d,updated),(True,[]))
        # No card detachment means the operation was NOT verified.
        ok,collateral=verify_change(reset,d,d)
        self.assertFalse(ok)
        self.assertTrue(collateral)

    def test_rpc_and_verification(self):
        import copy
        from board_import import rpc_request,verify_change
        class Codec:
            @staticmethod
            def string_field(n,v):return (n,v)
            @staticmethod
            def message(*args):return args
        p,d=fixture();p['characters'][CID]['selectedNodeIds']=['G-002']
        changes,_,_=plan(p,d)
        for kind,name,node in [('release','ReleaseNode','G-002'),('reset','ResetNode','G-001')]:
            c=next(x for x in changes if x.kind==kind)
            self.assertEqual(rpc_request(c,Codec),('rpc.api.SkillTree/'+name,((1,CID),(2,node))))
            after=copy.deepcopy(d);released=after['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']
            if kind=='release':released.append(node)
            else:released.remove(node)
            self.assertEqual(verify_change(c,d,after),(True,[]))
            released.append('Y-001')
            self.assertEqual(verify_change(c,d,after),(True,[CID]))
            self.assertEqual(verify_change(c,d,d),(False,[CID]))
if __name__=='__main__':unittest.main()
