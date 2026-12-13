import unittest
from board_compare import compare_board
from board_checks import checked_plan, preflight, reachable, costs, level_for, decode_balances
from board_metadata import Metadata
from metadata_refresh import validate
from board_import import Change

CID='chr-00001'
A='card-00012-4-cmmn-0000-00'
B='card-00030-5-uniq-0125-00'
def fixture():
    meta=Metadata()
    p={'name':'test','characters':{CID:{'selectedNodeIds':['B-002'],'connectCards':{'S-001':B}}}}
    d={'user':{'publicUserId':'test'},'userProfile':{'exp':0},
       'userCardList':[{'cardId':A},{'cardId':B}],
       'userCharacterSkillTreeList':[{'characterId':CID,'releasedSkillTreeNodeGroupIds':['S-001','B-001'],
       'connectedSkillTreeNodeGroupIds':['S-001'],'connectedSkillTreeNodeCardIds':[A]}],
       'materials':{'item-skill_tree_card-1':100},'boardPoints':{'skill_tree_point-chr-00001':100},
       'masterVersion':meta.data['masterVersion']}
    return meta,p,d
class CompareTests(unittest.TestCase):
    def test_exact_diff(self):
        m,p,d=fixture();v=compare_board(p,d,CID)
        self.assertEqual(v['add'],{'B-002'});self.assertEqual(v['remove'],{'B-001'})
        self.assertEqual(v['connectors'],[('S-001',A,B)])
        p['characters'][CID]['connectCards']={}
        self.assertEqual(compare_board(p,d,CID)['connectors'],[('S-001',A,'')])
    def test_unknown_board(self):
        m,p,d=fixture();d['userCharacterSkillTreeList']=[]
        self.assertFalse(compare_board(p,d,CID)['exists'])
    def test_grid(self):
        pos={'S-001':[0,0],'B-001':[-1,0],'B-002':[-2,0]}
        self.assertEqual(reachable(pos,{'B-002'}),{'S-001'})
        self.assertEqual(reachable(pos,{'B-001','B-002'}),set(pos))
    def test_validation(self):
        m,p,d=fixture();changes,_,_=checked_plan(p,d,m,'us')
        release=next(c for c in changes if c.kind=='release')
        self.assertTrue(release.ready,release.issue)
        self.assertEqual(costs(m,CID,'B-002',d)[0][1:],(20,100))
        d['materials']['item-skill_tree_card-1']=0
        self.assertIn('Insufficient',preflight(release,m,d,'us').issue)
        d['materials']=None
        self.assertIn('Balance unavailable',preflight(release,m,d,'us').issue)
        d['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds'].append('B-002')
        reset=Change(CID,'B-001','Unlocked','Locked',kind='reset')
        self.assertIn('dependent',preflight(reset,m,d,'us').issue)
        d['masterVersion']='different'
        self.assertIn('version',preflight(release,m,d,'us').issue)
        self.assertIn('JP',preflight(release,m,d,'jp').issue)
    def test_level_requirement(self):
        m,p,d=fixture()
        self.assertEqual(level_for(m,d),1)
        d['userProfile']['exp']=750
        self.assertEqual(level_for(m,d),3)
        self.assertIn('Requires player level',preflight(Change(CID,'S-002','Locked','Unlocked',kind='release'),m,
            {**d,'userCharacterSkillTreeList':[{'characterId':CID,'releasedSkillTreeNodeGroupIds':list(m.positions(CID)),
            'connectedSkillTreeNodeGroupIds':[],'connectedSkillTreeNodeCardIds':[]}]},'us').issue)
    def test_current_prefixed_level_condition_on_nene_g009(self):
        # Current public Condition.json uses fully qualified enum labels.
        # G-009 is an ordinary level-30 green board node, not unsupported.
        import copy
        cid='chr-00031'
        m,p,d=fixture()
        doc=copy.deepcopy(m.data)
        group='cd-player_level-30'
        self.assertEqual(doc['conditions'][group][0]['min'],'30')
        self.assertEqual(m.node(cid,'G-009')[5],group)
        d['userProfile']['exp']=next(exp for level,exp in doc['levels']
                                    if level==30)
        d['materials']={'item-skill_tree_allmember-1':3772}
        d['boardPoints']={doc['pointIds'][cid]:142}
        d['userCharacterSkillTreeList'][0]['characterId']=cid
        d['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']=[
            n for n in m.positions(cid) if n!='G-009'
        ]
        change=Change(cid,'G-009','Locked','Unlocked',kind='release')

        # The bundled (legacy) enum spelling continues to work.
        self.assertTrue(preflight(change,m,d,'us').ready)

        cond=doc['conditions'][group][0]
        cond['type']='ConditionType_CONDITION_TYPE_PLAYER_LEVEL'
        cond['minMaxType']='ConditionMinMaxType_CONDITION_MIN_MAX_TYPE_MIN'
        current=Metadata(doc)
        result=preflight(change,current,d,'us')
        self.assertTrue(result.ready,result.issue)

        # The new spelling still enforces level and material requirements.
        d['userProfile']['exp']=next(exp for level,exp in doc['levels']
                                    if level==29)
        self.assertIn('Requires player level 30',
                      preflight(change,current,d,'us').issue)
        d['userProfile']['exp']=next(exp for level,exp in doc['levels']
                                    if level==30)
        d['materials']['item-skill_tree_allmember-1']=79
        self.assertIn('Insufficient',preflight(change,current,d,'us').issue)

        # A different condition type must not be silently treated as level.
        d['materials']['item-skill_tree_allmember-1']=3772
        cond['type']='ConditionType_CONDITION_TYPE_CARD_GET'
        self.assertIn('Unsupported node requirement',
                      preflight(change,current,d,'us').issue)

    def test_unrelated_disconnected_branch_does_not_block(self):
        m,p,d=fixture()
        d['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds'].append('R-009')
        release=Change(CID,'B-002','Locked','Unlocked',kind='release')
        self.assertTrue(preflight(release,m,d,'us').ready)
        reset=Change(CID,'B-001','Unlocked','Locked',kind='reset')
        self.assertTrue(preflight(reset,m,d,'us').ready)
    def test_game_validation_keeps_material_checks(self):
        m,p,d=fixture()
        release=Change(CID,'B-005','Locked','Unlocked',kind='release')
        self.assertIn('neighboring',preflight(release,m,d,'us').issue)
        self.assertTrue(preflight(release,m,d,'us',server_check=True).ready)
        d['materials']={}
        self.assertIn('Insufficient',preflight(release,m,d,'us',server_check=True).issue)
        d['masterVersion']='different'
        self.assertIn('version',preflight(release,m,d,'us',server_check=True).issue)
    def test_explicit_connector_socket_is_kept_without_card_writes(self):
        from board_import import plan
        m,p,d=fixture()
        board=d['userCharacterSkillTreeList'][0]
        board['releasedSkillTreeNodeGroupIds'].append('S-002')
        board['connectedSkillTreeNodeGroupIds'].append('S-002')
        board['connectedSkillTreeNodeCardIds'].append(B)
        p['characters'][CID]['connectCards']['S-002']=B
        p['characters'][CID]['connectCards']['S-001']=A
        changes=plan(p,d)[0]
        self.assertFalse(any(c.kind=='connect' for c in changes))
        self.assertFalse(any(c.socket=='S-002' for c in changes))
        del p['characters'][CID]['connectCards']['S-002']
        reset=next(c for c in checked_plan(p,d,m,'us',server_check=True)[0]
                   if c.socket=='S-002' and c.kind=='reset')
        self.assertTrue(reset.ready,reset.issue)

    def test_equipped_socket_omitted_from_released_list_is_not_rebought(self):
        from board_import import plan
        m,p,d=fixture()
        board=d['userCharacterSkillTreeList'][0]
        board['connectedSkillTreeNodeGroupIds'].append('S-002')
        board['connectedSkillTreeNodeCardIds'].append(B)
        p['characters'][CID]['connectCards']['S-002']=B
        changes=plan(p,d)[0]
        self.assertFalse(any(c.socket=='S-002' for c in changes))
        del p['characters'][CID]['connectCards']['S-002']
        # Removing the socket from the desired profile now resets the socket
        # and its equipped card, without requiring a separate unlink RPC.
        changes=plan(p,d)[0]
        self.assertEqual([(c.kind,c.socket) for c in changes if c.socket=='S-002'],
                         [('reset','S-002')])
    def test_metadata_and_downgrade(self):
        import copy
        m,p,d=fixture()
        self.assertIn('Midnight Thrills',m.card_name(B))
        self.assertIn('Spellbinding Party',m.card_name('card-00037-5-uniq-0124-00'))
        self.assertEqual(validate(m.data,m.data),m.data)
        old=copy.deepcopy(m.data);del old['cards'][B]
        with self.assertRaises(ValueError):validate(old,m.data)
    def test_balance_decoder(self):
        class Schema:
            @staticmethod
            def field(message,name):
                return {('UserData','user_item_list'):1,('UserData','user_skill_tree_point_list'):2,
                    ('UserItem','item_id'):2,('UserItem','quantity'):4,('UserItem','expired_time'):3,
                    ('UserSkillTreePoint','skill_tree_point_id'):2,('UserSkillTreePoint','quantity'):3}[(message,name)]
        class Proto:
            get_list=staticmethod(lambda raw,n:raw.get(n,[]))
            decode=staticmethod(lambda raw:raw)
            get_str=staticmethod(lambda raw,n:raw.get(n,''))
            get_int=staticmethod(lambda raw,n:raw.get(n,0))
        v=decode_balances({1:[{2:'cube',4:20},{2:'cube',4:3},{2:'cube',3:1,4:90}],2:[{2:'point',3:5}]},Proto,Schema)
        self.assertEqual(v,{'materials':{'cube':23},'boardPoints':{'point':5}})
if __name__=='__main__':unittest.main()
