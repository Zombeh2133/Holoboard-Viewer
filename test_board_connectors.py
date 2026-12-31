"""Offline tests for verified connector placements, replacements and socket purchases."""
import copy
import unittest
from unittest.mock import Mock

from board_checks import checked_plan
from board_connectors import (
    CONNECT_METHOD, apply_connector_once, connector_plan, connector_rpc_request,
    verify_connector, active_connector_batch_plan, apply_active_connectors,
    PURCHASE_METHOD, socket_purchase_rpc_request, apply_socket_purchase, verify_socket_purchase,
)
from board_import import CARD_ALIASES, RPC_METHODS, rpc_request
from board_metadata import Metadata
from board_paths import _graph, _route
from test_board_compare import A, B, fixture

CID = 'chr-00001'
SOCKET = 'S-004'


def case(*, locked=False, occupied=False):
    meta, profile, data = fixture()
    profile['characters'][CID]['connectCards'] = {SOCKET: B}
    valid = {n for n in meta.positions(CID) if meta.node(CID, n)}
    route = _route(_graph(meta.positions(CID), valid), {'S-001'}, SOCKET)
    assert route[-1] == SOCKET
    board = data['userCharacterSkillTreeList'][0]
    board['releasedSkillTreeNodeGroupIds'] = list(route[:-1] if locked else route)
    board['connectedSkillTreeNodeGroupIds'] = [SOCKET] if occupied else []
    board['connectedSkillTreeNodeCardIds'] = [A] if occupied else []
    data['userProfile']['exp'] = next(exp for level, exp in meta.data['levels'] if level == 30)
    return meta, profile, data


def assign(data, *, add_socket=False, spend=False, target=B):
    updated = copy.deepcopy(data)
    board = updated['userCharacterSkillTreeList'][0]
    cards = dict(zip(board['connectedSkillTreeNodeGroupIds'], board['connectedSkillTreeNodeCardIds']))
    cards[SOCKET] = target
    board['connectedSkillTreeNodeGroupIds'] = list(cards)
    board['connectedSkillTreeNodeCardIds'] = list(cards.values())
    if add_socket and SOCKET not in board['releasedSkillTreeNodeGroupIds']:
        board['releasedSkillTreeNodeGroupIds'].append(SOCKET)
    if spend:
        updated['boardPoints']['skill_tree_point-' + CID] -= 1
    return updated


def purchase(data, *, spend=True):
    updated=copy.deepcopy(data)
    board=updated['userCharacterSkillTreeList'][0]
    if SOCKET not in board['releasedSkillTreeNodeGroupIds']:
        board['releasedSkillTreeNodeGroupIds'].append(SOCKET)
    if spend:
        updated['boardPoints']['skill_tree_point-'+CID]-=1
    return updated


class ConnectTests(unittest.TestCase):
    def select(self, m, p, d):
        changes = connector_plan(p, d, m, 'us')
        self.assertEqual(len(changes), 1)
        self.assertTrue(changes[0].ready, changes[0].issue)
        return changes[0]

    def test_proto_has_exact_scalars_and_node_writer_still_rejects(self):
        m, p, d = case()
        change = self.select(m, p, d)
        class Proto:
            @staticmethod
            def string_field(num, value):
                return (num, value)
            @staticmethod
            def message(*fields):
                return fields
        self.assertEqual(connector_rpc_request(change, Proto),
            (CONNECT_METHOD, ((1, CID), (2, SOCKET), (3, B))))
        self.assertNotIn(CONNECT_METHOD, RPC_METHODS.values())
        with self.assertRaises((ValueError, AttributeError)):
            rpc_request(change, Proto)

    def test_active_empty_socket_and_replacement(self):
        for occupied in (False, True):
            with self.subTest(occupied=occupied):
                m, p, d = case(occupied=occupied)
                change = self.select(m, p, d)
                self.assertFalse(change.locked)
                self.assertEqual(change.before, A if occupied else '')
                self.assertTrue(verify_connector(change, m, d, assign(d))[0])

    def test_purchase_then_approved_separate_card_placement(self):
        m,p,d=case(locked=True)
        change=self.select(m,p,d)
        self.assertTrue(change.locked)
        good=purchase(d)
        self.assertTrue(verify_socket_purchase(change,m,d,good)[0])
        read=Mock(side_effect=[copy.deepcopy(d),good])
        modify=Mock()
        result=apply_socket_purchase(p,d,m,'us','test',change,read,modify)
        self.assertEqual(result.status,'verified')
        self.assertIn('active and empty',result.reason)
        self.assertEqual(read.call_count,2)
        modify.assert_called_once_with(change)
        # The card operation requires a distinct, freshly confirmed active change.
        active=self.select(m,p,good)
        self.assertFalse(active.locked)
        sent=Mock()
        result=apply_connector_once(p,good,m,'us','test',active,
            Mock(side_effect=[good,assign(good)]),sent)
        self.assertEqual(result.status,'verified')
        sent.assert_called_once_with(active)

    def test_locked_connectnode_is_no_longer_allowed(self):
        m,p,d=case(locked=True)
        change=self.select(m,p,d)
        modify=Mock()
        with self.assertRaisesRegex(ValueError,'Purchase a locked socket separately'):
            apply_connector_once(p,d,m,'us','test',change,lambda:d,modify)
        modify.assert_not_called()
        self.assertFalse(verify_connector(change,m,d,assign(d))[0])

    def test_purchase_exact_rpc_and_no_blank_card_or_extra_nodes(self):
        m,p,d=case(locked=True)
        change=self.select(m,p,d)
        class Proto:
            @staticmethod
            def string_field(num,value):return (num,value)
            @staticmethod
            def message(*fields):return fields
        self.assertEqual(socket_purchase_rpc_request(change,Proto),
            (PURCHASE_METHOD,((1,CID),(2,SOCKET))))
        with self.assertRaises(ValueError):
            connector_rpc_request(change,Proto)
        with self.assertRaises(ValueError):
            socket_purchase_rpc_request(self.select(m,p,purchase(d)),Proto)

    def test_purchase_requires_explicit_released_socket_and_no_card(self):
        m,p,d=case(locked=True)
        change=self.select(m,p,d)
        self.assertFalse(verify_socket_purchase(change,m,d,d)[0])
        self.assertFalse(verify_socket_purchase(change,m,d,assign(d,add_socket=True))[0])
        # Empty connector records without a released node are not proof of purchase.
        empty=copy.deepcopy(d)
        empty['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeGroupIds']=[SOCKET]
        empty['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeCardIds']=['']
        self.assertFalse(verify_socket_purchase(change,m,d,empty)[0])

    def test_locked_socket_node_rpc_remains_blocked(self):
        m, p, d = case(locked=True)
        change = next(c for c in checked_plan(p,d,m,'us')[0] if c.socket == SOCKET)
        self.assertFalse(change.ready)
        self.assertIn('in-game action', change.issue)
        self.select(m,p,d)

    def test_ownership_master_region_and_balance_preflight(self):
        m, p, d = case()
        for key, value, reason in [
            ('userCardList', [{'cardId': A}], 'not owned'),
            ('masterVersion', 'different', 'master version'),
            ('masterVersion', None, 'master version'),
            ('boardPoints', None, 'balances unavailable'),
        ]:
            with self.subTest(key=key,value=value):
                again = copy.deepcopy(d)
                again[key] = value
                self.assertIn(reason, connector_plan(p, again, m, 'us')[0].issue)
        self.assertIn('JP', connector_plan(p, d, m, 'jp')[0].issue)

    def test_no_implicit_cards_and_root_card_is_active(self):
        m, p, d = case()
        p['characters'][CID]['connectCards'] = {}
        p['characters'][CID]['selectedNodeIds'] = [SOCKET]
        self.assertEqual(connector_plan(p,d,m,'us'), [])
        p['characters'][CID]['connectCards'] = {'S-001': B}
        c=self.select(m,p,d)
        self.assertEqual(c.socket,'S-001')
        self.assertFalse(c.locked)
        after=copy.deepcopy(d)
        after['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeGroupIds']=['S-001']
        after['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeCardIds']=[B]
        self.assertTrue(verify_connector(c,m,d,after)[0])

    def test_card_alias_resolves_to_owned_master_id(self):
        m, p, d = case()
        alias, card = next(iter(CARD_ALIASES.items()))
        self.assertIn(card,m.data['cards'])
        p['characters'][CID]['connectCards'][SOCKET] = alias
        d['userCardList'].append({'cardId': card})
        self.assertEqual(self.select(m,p,d).after, card)

    def test_active_card_used_on_another_board_can_be_requested_without_relocation(self):
        m,p,d=case(occupied=True)
        d['userCharacterSkillTreeList'].append({
            'characterId': 'chr-00002','releasedSkillTreeNodeGroupIds': [],
            'connectedSkillTreeNodeGroupIds':['S-001'],'connectedSkillTreeNodeCardIds':[B],
        })
        change=self.select(m,p,d)
        updated=assign(d)
        self.assertTrue(verify_connector(change,m,d,updated)[0])
        # The server may not silently relocate the card from the other board.
        updated['userCharacterSkillTreeList'][1]['connectedSkillTreeNodeGroupIds']=[]
        updated['userCharacterSkillTreeList'][1]['connectedSkillTreeNodeCardIds']=[]
        self.assertFalse(verify_connector(change,m,d,updated)[0])

    def test_locked_purchase_keeps_original_relocation_guard(self):
        m,p,d=case(locked=True)
        d['userCharacterSkillTreeList'].append({
            'characterId': 'chr-00002','releasedSkillTreeNodeGroupIds': [],
            'connectedSkillTreeNodeGroupIds':['S-001'],'connectedSkillTreeNodeCardIds':[B],
        })
        self.assertIn('already connected',connector_plan(p,d,m,'us')[0].issue)

    def test_locked_preflight_level_points_and_path(self):
        m,p,d=case(locked=True)
        low=copy.deepcopy(d);low['userProfile']['exp']=0
        self.assertIn('Requires player level',connector_plan(p,low,m,'us')[0].issue)
        no=copy.deepcopy(d);no['boardPoints']={}
        self.assertIn('Insufficient Board points',connector_plan(p,no,m,'us')[0].issue)
        far=copy.deepcopy(d);far['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']=['S-001']
        self.assertIn('connecting path',connector_plan(p,far,m,'us')[0].issue)

    def test_fresh_snapshot_must_match_confirmation(self):
        m,p,d=case(locked=True)
        change=self.select(m,p,d)
        modify=Mock()
        changed=copy.deepcopy(d);changed['boardPoints']['skill_tree_point-'+CID]-=1
        with self.assertRaisesRegex(ValueError,'changed since Compare'):
            apply_socket_purchase(p,d,m,'us','test',change,lambda:changed,modify)
        modify.assert_not_called()
        with self.assertRaisesRegex(ValueError,'changed since Compare'):
            apply_socket_purchase(p,d,m,'us','other',change,lambda:d,modify)
        modify.assert_not_called()

    def test_rejected_unchanged_and_no_retry(self):
        m,p,d=case(locked=True)
        change=self.select(m,p,d)
        class GameError(Exception):
            pass
        modify=Mock(side_effect=GameError('HTTP 200, gRPC 3; sensitive token=xxx'))
        result=apply_socket_purchase(p,d,m,'us','test',change,lambda:copy.deepcopy(d),modify)
        self.assertEqual(result.status,'rejected')
        self.assertIn('HTTP 200, gRPC 3',result.reason)
        self.assertNotIn('xxx',result.reason)
        modify.assert_called_once_with(change)

    def test_rejection_with_changed_state_is_uncertain(self):
        m,p,d=case(locked=True)
        change=self.select(m,p,d)
        read=Mock(side_effect=[d,assign(d)])
        modify=Mock(side_effect=RuntimeError('gRPC 3'))
        result=apply_socket_purchase(p,d,m,'us','test',change,read,modify)
        self.assertEqual(result.status,'uncertain')
        modify.assert_called_once_with(change)

    def test_unexpected_nodes_cards_or_spend_are_not_verified(self):
        m,p,d=case(locked=True)
        change=self.select(m,p,d)
        for mutate in (
            lambda a:a['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds'].append('R-001'),
            lambda a:a['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeGroupIds'].append('S-001'),
            lambda a:a['boardPoints'].__setitem__('skill_tree_point-'+CID,0),
            lambda a:a['materials'].__setitem__('item-skill_tree_card-1',99),
            lambda a:a['userCardList'].pop(),
            lambda a:a['user'].__setitem__('publicUserId','other'),
        ):
            a=purchase(d)
            mutate(a)
            read=Mock(side_effect=[d,a])
            modify=Mock()
            result=apply_socket_purchase(p,d,m,'us','test',change,read,modify)
            self.assertEqual(result.status,'uncertain',result.reason)
            modify.assert_called_once_with(change)

    def test_verification_read_failure_is_uncertain_no_retry(self):
        m,p,d=case()
        change=self.select(m,p,d)
        read=Mock(side_effect=[d,OSError('unavailable')])
        modify=Mock()
        result=apply_connector_once(p,d,m,'us','test',change,read,modify)
        self.assertEqual(result.status,'uncertain')
        modify.assert_called_once_with(change)

    def test_active_connectnode_rejection_unchanged(self):
        m,p,d=case()
        change=self.select(m,p,d)
        modify=Mock(side_effect=RuntimeError('gRPC 3'))
        result=apply_connector_once(p,d,m,'us','test',change,lambda:copy.deepcopy(d),modify)
        self.assertEqual(result.status,'rejected')
        self.assertIn('ConnectNode rejected',result.reason)
        modify.assert_called_once_with(change)

    def test_purchase_verification_read_failure(self):
        m,p,d=case(locked=True)
        change=self.select(m,p,d)
        read=Mock(side_effect=[d,OSError('unavailable')])
        modify=Mock()
        result=apply_socket_purchase(p,d,m,'us','test',change,read,modify)
        self.assertEqual(result.status,'uncertain')
        modify.assert_called_once_with(change)

    def test_already_matching_card_no_request(self):
        m,p,d=case()
        self.assertEqual(connector_plan(p,assign(d),m,'us'),[])


class ActiveBatchTests(unittest.TestCase):
    def case(self, *, locked=False):
        m,p,d=case(locked=locked)
        p['characters'][CID]['connectCards']['S-001']=A
        return m,p,d

    def run_batch(self,m,p,d,*,cancelled=lambda:False,fail_at=None, collateral_at=None):
        approved=active_connector_batch_plan(connector_plan(p,d,m,'us'))
        state=copy.deepcopy(d)
        sent=[]
        def read():
            return copy.deepcopy(state)
        def modify(change):
            sent.append(change)
            if fail_at==len(sent):
                raise RuntimeError('HTTP 200, gRPC 3')
            board=next(b for b in state['userCharacterSkillTreeList'] if b['characterId']==change.character)
            cards=dict(zip(board['connectedSkillTreeNodeGroupIds'],board['connectedSkillTreeNodeCardIds']))
            cards[change.socket]=change.after
            board['connectedSkillTreeNodeGroupIds']=list(cards)
            board['connectedSkillTreeNodeCardIds']=list(cards.values())
            if collateral_at==len(sent):
                board['releasedSkillTreeNodeGroupIds'].append('R-001')
        result=apply_active_connectors(p,d,m,'us','test',approved,read,modify,
                                       lambda:cancelled() or False)
        return result,sent,state

    def test_all_active_sockets_verified_sequentially(self):
        m,p,d=self.case()
        cards=[A,B]+[c for c in m.data['cards'] if c not in (A,B)][:2]
        p['characters'][CID]['connectCards']=dict(zip(('S-001','S-002','S-003','S-004'),cards))
        d['userCardList']=[{'cardId':c} for c in cards]
        d['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']=['S-001','S-002','S-003','S-004']
        result,sent,state=self.run_batch(m,p,d)
        self.assertEqual(result.status,'verified',result.reason)
        self.assertEqual(result.applied,4)
        self.assertEqual([c.socket for c in sent],['S-001','S-002','S-003','S-004'])
        self.assertEqual(connector_plan(p,state,m,'us'),[])

    def test_bulk_excludes_locked_but_allows_duplicate_targets(self):
        m,p,d=self.case(locked=True)
        changes=connector_plan(p,d,m,'us')
        self.assertEqual([c.socket for c in active_connector_batch_plan(changes)],['S-001'])
        result,sent,state=self.run_batch(m,p,d)
        self.assertEqual(result.applied,1)
        self.assertEqual([c.socket for c in sent],['S-001'])
        self.assertTrue(connector_plan(p,state,m,'us')[0].locked)
        m,p,d=self.case()
        p['characters'][CID]['connectCards']['S-001']=B
        result,sent,state=self.run_batch(m,p,d)
        self.assertEqual(result.status,'verified',result.reason)
        self.assertEqual(result.applied,2)
        self.assertEqual([c.after for c in sent],[B,B])
        self.assertEqual(connector_plan(p,state,m,'us'),[])

    def test_reject_locked_batch_before_write(self):
        m,p,d=self.case(locked=True)
        modify=Mock()
        with self.assertRaisesRegex(ValueError,'Invalid active connector batch'):
            apply_active_connectors(p,d,m,'us','test',connector_plan(p,d,m,'us'),lambda:d,modify)
        modify.assert_not_called()

    def test_replacement_batch_with_multiple_members_and_reused_cards(self):
        m,p,d=case(occupied=True)
        other='chr-00002'
        p['characters'][other]={'selectedNodeIds':[], 'connectCards':{'S-001':B}}
        d['userCharacterSkillTreeList'].append({
            'characterId':other, 'releasedSkillTreeNodeGroupIds':[],
            'connectedSkillTreeNodeGroupIds':['S-001'], 'connectedSkillTreeNodeCardIds':[A],
        })
        result,sent,state=self.run_batch(m,p,d)
        self.assertEqual(result.status,'verified',result.reason)
        self.assertEqual(result.applied,2)
        self.assertTrue(all(c.before==A and c.after==B for c in sent))
        self.assertEqual(connector_plan(p,state,m,'us'),[])
        self.assertEqual(state['boardPoints'],d['boardPoints'])
        self.assertEqual(state['materials'],d['materials'])

    def test_batch_prefers_freeing_card_before_reusing_it(self):
        m,p,d=self.case()
        third=next(c for c in m.data['cards'] if c not in (A,B))
        p['characters'][CID]['connectCards']={'S-001':B,SOCKET:third}
        d['userCardList'].append({'cardId':third})
        board=d['userCharacterSkillTreeList'][0]
        board['connectedSkillTreeNodeGroupIds']=['S-001',SOCKET]
        board['connectedSkillTreeNodeCardIds']=[A,B]
        result,sent,state=self.run_batch(m,p,d)
        self.assertEqual(result.status,'verified',result.reason)
        self.assertEqual([c.socket for c in sent],[SOCKET,'S-001'])
        self.assertEqual(connector_plan(p,state,m,'us'),[])

    def test_batch_skips_definite_rejection_and_continues_without_retry(self):
        m,p,d=self.case()
        result,sent,state=self.run_batch(m,p,d,fail_at=1)
        self.assertEqual(result.status,'partial')
        self.assertEqual(result.applied,1)
        self.assertEqual(len(sent),2)
        self.assertNotEqual(sent[0].socket,sent[1].socket)
        self.assertEqual(connector_plan(p,state,m,'us')[0].socket,sent[0].socket)
        self.assertIn('1 placement(s) rejected',result.reason)

    def test_batch_stops_on_unexpected_collateral(self):
        m,p,d=self.case()
        result,sent,_=self.run_batch(m,p,d,collateral_at=1)
        self.assertEqual(result.status,'uncertain')
        self.assertEqual(result.applied,0)
        self.assertEqual(len(sent),1)

    def test_cancel_between_writes(self):
        m,p,d=self.case()
        cancelled=Mock(side_effect=[False,True])
        result,sent,_=self.run_batch(m,p,d,cancelled=cancelled)
        self.assertEqual(result.status,'cancelled')
        self.assertEqual(result.applied,1)
        self.assertEqual(len(sent),1)


if __name__ == '__main__':
    unittest.main()
