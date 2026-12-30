"""Explicit ConnectNode placements; locked sockets remain single tests."""
from dataclasses import dataclass, replace
from collections import Counter

from board_import import CARD, CARD_ALIASES, CHAR, live_state
from board_checks import reachable, unlock_requirements
from board_batch import _safe_rpc_error

CONNECT_METHOD = 'rpc.api.SkillTree/ConnectNode'
CONNECTOR_SOCKETS = {'S-001', 'S-002', 'S-003', 'S-004'}


@dataclass(frozen=True)
class ConnectorChange:
    character: str
    socket: str
    before: str
    after: str
    locked: bool
    issue: str = ''

    @property
    def ready(self):
        return not self.issue and bool(self.after) and self.before != self.after


@dataclass(frozen=True)
class ConnectorResult:
    status: str
    reason: str
    data: dict | None = None


def connector_plan(profile, data, meta, region):
    """Only explicit card placements from the imported JSON; never infer a card."""
    _, owned, boards = live_state(data)
    changes = []
    for cid, board in sorted(profile['characters'].items()):
        released, cards = boards.get(cid, (set(), {}))
        for socket, requested in sorted(board.get('connectCards', {}).items()):
            target = CARD_ALIASES.get(requested, requested)
            current = cards.get(socket, '')
            if target == current:
                continue
            locked = socket != 'S-001' and socket not in released and socket not in cards
            change = ConnectorChange(cid, socket, current, target, locked)
            issue = ''
            if region not in ('us', 'as'):
                issue = 'JP connector rules are not verified'
            elif not data.get('masterVersion') or data['masterVersion'] != meta.data.get('masterVersion'):
                issue = 'Live master version differs or is unavailable; refresh metadata'
            elif socket not in CONNECTOR_SOCKETS:
                issue = 'Unknown connector socket'
            elif not CHAR.fullmatch(cid) or cid not in boards:
                issue = 'No live board for character'
            elif not CARD.fullmatch(target) or target not in meta.data.get('cards', {}):
                issue = 'Unknown card in current metadata'
            elif target not in owned:
                issue = 'Requested card is not owned'
            elif not all(isinstance(data.get(k), dict) for k in ('materials', 'boardPoints')):
                issue = 'Live material or board-point balances unavailable'
            else:
                pos = meta.positions(cid)
                active = set(released) | set(cards) | {'S-001'}
                if socket not in pos or not meta.node(cid, socket) or not active <= set(pos):
                    issue = 'Socket or live board coordinates unavailable'
                # Do not risk relocating a card from a different socket: the
                # game's duplicate-use/automatic relocation rules are unknown.
                else:
                    for other_cid, (_, other_cards) in sorted(boards.items()):
                        for other_socket, card in sorted(other_cards.items()):
                            if card == target and (other_cid, other_socket) != (cid, socket):
                                issue = f'Card already connected at {meta.name(other_cid)} / {other_socket}; move manually'
                                break
                        if issue:
                            break
                if not issue and locked:
                    issue = unlock_requirements(meta, cid, socket, data)
                    if not issue and socket not in reachable(pos, active | {socket}):
                        issue = 'Unlock the connecting path first; no unapproved route purchases'
            changes.append(replace(change, issue=issue))
    return changes


def connector_rpc_request(change, proto):
    """The exact three scalar fields from SkillTreeConnectNodeRequest."""
    if (not isinstance(change, ConnectorChange) or not change.ready
            or not CHAR.fullmatch(change.character)
            or change.socket not in CONNECTOR_SOCKETS
            or (change.socket == 'S-001' and change.locked)
            or not CARD.fullmatch(change.after)):
        raise ValueError('Connector placement is not eligible')
    return CONNECT_METHOD, proto.message(
        proto.string_field(1, change.character),
        proto.string_field(2, change.socket),
        proto.string_field(3, change.after),
    )


def snapshot_equal(before, after):
    return (live_state(before) == live_state(after)
            and before.get('masterVersion') == after.get('masterVersion')
            and before.get('materials') == after.get('materials')
            and before.get('boardPoints') == after.get('boardPoints'))


def _approved_spend(change, meta):
    """At most the displayed socket unlock cost, never an unapproved route."""
    limits = {'materials': {}, 'boardPoints': {}}
    if change.locked:
        row = meta.node(change.character, change.socket)
        for rid, qty in row[4]:
            limits['materials'][rid] = limits['materials'].get(rid, 0) + int(qty)
        if row[3]:
            limits['boardPoints'][meta.data['pointIds'][change.character]] = int(row[3])
    return limits


def verify_connector(change, meta, before, after):
    """Accept the requested assignment and optional activation of that socket only."""
    uid, owned, old = live_state(before)
    new_uid, new_owned, new = live_state(after)
    if uid != new_uid or owned != new_owned or before.get('masterVersion') != after.get('masterVersion'):
        return False, 'Account, owned cards or master version changed'
    if change.character not in old or change.character not in new or set(old) != set(new):
        return False, 'Live board list changed'
    old_released, old_cards = old[change.character]
    released, cards = new[change.character]
    expected_cards = dict(old_cards)
    expected_cards[change.socket] = change.after
    if cards.get(change.socket) != change.after:
        return False, 'Requested connector card was not placed'
    if cards != expected_cards:
        return False, 'Unexpected connector changes on selected board'
    # An equipped socket counts as active even if the released-node list
    # omits it. The server may also explicitly add that one socket.
    if released not in (old_released, old_released | {change.socket}):
        return False, 'Unexpected node unlocks or resets on selected board'
    if any(new[cid] != value for cid, value in old.items() if cid != change.character):
        return False, 'An unrelated board changed'
    for kind, allowed in _approved_spend(change, meta).items():
        a, b = before.get(kind), after.get(kind)
        if not isinstance(a, dict) or not isinstance(b, dict):
            return False, 'Cannot verify actual ' + kind + ' balances'
        for rid in set(a) | set(b):
            spent = a.get(rid, 0) - b.get(rid, 0)
            if spent < 0 or spent > allowed.get(rid, 0):
                return False, 'Unexpected ' + kind + ' balance change'
    info = ('Locked socket is now active with the requested card.'
            if change.locked else 'Requested card is equipped in the selected socket.')
    return True, info


def apply_connector_once(profile, snapshot, meta, region, expected_uid, change, read, modify):
    """Recheck the reviewed snapshot, do one write maximum, then verify."""
    fresh = read()
    if live_state(fresh)[0] != expected_uid or not snapshot_equal(snapshot, fresh):
        raise ValueError('Account or board/balances changed since Compare; compare again before placing a card')
    if not change.ready or change not in connector_plan(profile, fresh, meta, region):
        raise ValueError('Confirmed connector placement is no longer eligible; compare again')
    # Validate spend data before any write.
    _approved_spend(change, meta)
    try:
        modify(change)
    except Exception as exc:
        details = _safe_rpc_error(exc)
        try:
            updated = read()
            unchanged = snapshot_equal(fresh, updated)
        except Exception:
            updated, unchanged = None, False
        if 'gRPC 3' in details and unchanged:
            return ConnectorResult('rejected', f'ConnectNode rejected ({details}); live board and balances confirmed unchanged. Compare with game before another attempt. No automatic retry.', updated)
        return ConnectorResult('uncertain', f'ConnectNode returned {details}; outcome uncertain. Inspect the game and compare again. No automatic retry.', updated)
    try:
        updated = read()
        ok, reason = verify_connector(change, meta, fresh, updated)
    except Exception:
        return ConnectorResult('uncertain', 'ConnectNode was sent, but verification failed. Inspect the game and compare again. No automatic retry.')
    if not ok:
        return ConnectorResult('uncertain', 'ConnectNode not verified: ' + reason + '. Inspect the game and compare again. No automatic retry.', updated)
    return ConnectorResult('verified', 'ConnectNode verified: ' + reason, updated)


@dataclass(frozen=True)
class ConnectorBatchResult:
    status: str
    reason: str
    data: dict | None
    applied: int
    total: int


def active_connector_batch_plan(changes):
    """Select eligible active sockets only; do not guess which duplicate target wins."""
    eligible = [c for c in changes if c.ready and not c.locked]
    counts = Counter(c.after for c in eligible)
    return tuple(c for c in eligible if counts[c.after] == 1)


def apply_active_connectors(profile, snapshot, meta, region, expected_uid, approved,
                            read, modify, cancelled=lambda: False, progress=lambda _: None):
    """Apply only the reviewed, eligible active socket assignments, one verified RPC at a time."""
    approved = tuple(approved)
    total = len(approved)
    current = snapshot
    allowed = set(active_connector_batch_plan(connector_plan(profile, snapshot, meta, region)))
    if (not approved or len(set(approved)) != total or any(c not in allowed for c in approved)):
        raise ValueError('Invalid active connector batch; compare again')
    done = 0
    for change in approved:
        if cancelled():
            return ConnectorBatchResult('cancelled', 'Stopped between verified connector writes.',
                                        current, done, total)
        progress(f'{done}/{total} verified — ConnectNode: {meta.name(change.character)} / {change.socket} → {change.after}')
        try:
            result = apply_connector_once(profile, current, meta, region, expected_uid,
                                          change, read, modify)
        except Exception as exc:
            return ConnectorBatchResult('uncertain',
                'Connector batch could not revalidate the next placement (' + _safe_rpc_error(exc) +
                '). Compare with game again. No automatic retry.', None, done, total)
        progress(result.reason)
        if result.status != 'verified':
            return ConnectorBatchResult(result.status, result.reason, result.data, done, total)
        current = result.data
        done += 1
    return ConnectorBatchResult('verified', 'All approved active connector placements verified.',
                                current, done, total)
