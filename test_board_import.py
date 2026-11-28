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
        p,d=fixture();changes,a,r=plan(p,d);self.assertEqual((a,r),(0,0));self.assertTrue(changes[0].ready)
        self.assertEqual(confirm_single(p,d,'TEST',changes[0]),changes[0])
        with self.assertRaises(ValueError):confirm_single(p,d,'OTHER',changes[0])
        d['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeCardIds']=[B]
        self.assertEqual(plan(p,d)[0],[])
        with self.assertRaises(ValueError):confirm_single(p,d,'TEST',changes[0])
    def test_alias_and_unowned(self):
        p,d=fixture();p['characters'][CID]['connectCards']['S-001']='card-unknown-alias'
        self.assertFalse(plan(p,d)[0][0].ready)
        p,d=fixture();d['userCardList'].pop();self.assertFalse(plan(p,d)[0][0].ready)
    def test_known_summer_alias(self):
        from board_import import CARD_ALIASES
        for alias,actual in CARD_ALIASES.items():
            p,d=fixture();p['characters'][CID]['connectCards']['S-001']=alias
            d['userCardList'].append({'cardId':actual})
            d['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeCardIds']=[actual]
            self.assertEqual(plan(p,d)[0],[])
            d['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeCardIds']=[A]
            self.assertEqual(plan(p,d)[0][0].after,actual)
            self.assertTrue(plan(p,d)[0][0].ready)
            d['userCardList'].pop()
            self.assertFalse(plan(p,d)[0][0].ready)
    def test_omission_not_removal(self):
        p,d=fixture();p['characters'][CID]['connectCards']={}
        self.assertFalse(plan(p,d)[0][0].ready)
    def test_card_elsewhere(self):
        p,d=fixture();d['userCharacterSkillTreeList'].append({'characterId':'chr-00002','releasedSkillTreeNodeGroupIds':[],'connectedSkillTreeNodeGroupIds':['S-001'],'connectedSkillTreeNodeCardIds':[B]})
        self.assertFalse(plan(p,d)[0][0].ready)
    def test_node_operations(self):
        p,d=fixture();p['characters'][CID]['selectedNodeIds']=['G-002']
        changes,a,r=plan(p,d);self.assertEqual((a,r),(1,1))
        nodes={c.kind:c for c in changes if c.kind!='connect'}
        self.assertEqual(nodes['release'].socket,'G-002');self.assertEqual(nodes['reset'].socket,'G-001')
        self.assertTrue(all(c.ready for c in nodes.values()))
        self.assertEqual(confirm_single(p,d,'TEST',nodes['reset']),nodes['reset'])
    def test_socket_reset_blocked(self):
        p,d=fixture();board=d['userCharacterSkillTreeList'][0]
        board['releasedSkillTreeNodeGroupIds'].append('S-002')
        board['connectedSkillTreeNodeGroupIds'].append('S-002');board['connectedSkillTreeNodeCardIds'].append(B)
        changes,_,_=plan(p,d)
        self.assertFalse(next(c for c in changes if c.kind=='reset').ready)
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
