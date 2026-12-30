"""Offline tests for the single, explicitly confirmed connector experiment."""
import copy
import unittest
from unittest.mock import Mock

from board_checks import checked_plan
from board_connectors import (
    CONNECT_METHOD, apply_connector_once, connector_plan, connector_rpc_request,
    verify_connector,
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

    def test_locked_socket_activation_with_explicit_socket_and_cost(self):
        m, p, d = case(locked=True)
        change = self.select(m, p, d)
        self.assertTrue(change.locked)
        good = assign(d, add_socket=True, spend=True)
        self.assertTrue(verify_connector(change, m, d, good)[0])
        read = Mock(side_effect=[copy.deepcopy(d), good])
        modify = Mock()
        result = apply_connector_once(p, d, m, 'us', 'test', change, read, modify)
        self.assertEqual(result.status, 'verified')
        self.assertIn('Locked socket is now active', result.reason)
        self.assertEqual(read.call_count, 2)
        modify.assert_called_once_with(change)

    def test_connector_mapping_activates_socket_without_released_id(self):
        m, p, d = case(locked=True)
        change = self.select(m, p, d)
        self.assertTrue(verify_connector(change, m, d, assign(d))[0])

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

    def test_no_implicit_cards_or_root_writes(self):
        m, p, d = case()
        p['characters'][CID]['connectCards'] = {}
        p['characters'][CID]['selectedNodeIds'] = [SOCKET]
        self.assertEqual(connector_plan(p,d,m,'us'), [])
        p['characters'][CID]['connectCards'] = {'S-001': B}
        self.assertIn('Center socket', connector_plan(p,d,m,'us')[0].issue)

    def test_card_alias_resolves_to_owned_master_id(self):
        m, p, d = case()
        alias, card = next(iter(CARD_ALIASES.items()))
        self.assertIn(card,m.data['cards'])
        p['characters'][CID]['connectCards'][SOCKET] = alias
        d['userCardList'].append({'cardId': card})
        self.assertEqual(self.select(m,p,d).after, card)

    def test_card_already_placed_is_not_relocated(self):
        m,p,d = case()
        d['userCharacterSkillTreeList'].append({
            'characterId': 'chr-00002','releasedSkillTreeNodeGroupIds': [],
            'connectedSkillTreeNodeGroupIds':['S-001'],'connectedSkillTreeNodeCardIds':[B],
        })
        self.assertIn('already connected', connector_plan(p,d,m,'us')[0].issue)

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
            apply_connector_once(p,d,m,'us','test',change,lambda:changed,modify)
        modify.assert_not_called()
        with self.assertRaisesRegex(ValueError,'changed since Compare'):
            apply_connector_once(p,d,m,'us','other',change,lambda:d,modify)
        modify.assert_not_called()

    def test_rejected_unchanged_and_no_retry(self):
        m,p,d=case(locked=True)
        change=self.select(m,p,d)
        class GameError(Exception):
            pass
        modify=Mock(side_effect=GameError('HTTP 200, gRPC 3; sensitive token=xxx'))
        result=apply_connector_once(p,d,m,'us','test',change,lambda:copy.deepcopy(d),modify)
        self.assertEqual(result.status,'rejected')
        self.assertIn('HTTP 200, gRPC 3',result.reason)
        self.assertNotIn('xxx',result.reason)
        modify.assert_called_once_with(change)

    def test_rejection_with_changed_state_is_uncertain(self):
        m,p,d=case(locked=True)
        change=self.select(m,p,d)
        read=Mock(side_effect=[d,assign(d)])
        modify=Mock(side_effect=RuntimeError('gRPC 3'))
        result=apply_connector_once(p,d,m,'us','test',change,read,modify)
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
            a=assign(d,add_socket=True)
            mutate(a)
            read=Mock(side_effect=[d,a])
            modify=Mock()
            result=apply_connector_once(p,d,m,'us','test',change,read,modify)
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

    def test_already_matching_card_no_request(self):
        m,p,d=case()
        self.assertEqual(connector_plan(p,assign(d),m,'us'),[])


if __name__ == '__main__':
    unittest.main()
