"""Verified card placements and explicitly confirmed single socket purchase tests."""
from dataclasses import dataclass, replace

from board_import import CARD, CARD_ALIASES, CHAR, RPC_METHODS, live_state
from board_checks import reachable, unlock_requirements
from board_batch import _safe_rpc_error

CONNECT_METHOD = 'rpc.api.SkillTree/ConnectNode'
PURCHASE_METHOD = RPC_METHODS['release']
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
                # Active connectors may use the same card ID on other boards,
                # or replace the card currently occupying this socket. Let the
                # server validate the assignment and verify that no other
                # socket was changed. Preserve the old locked-purchase guard.
                elif locked:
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
            or change.locked
            or not CARD.fullmatch(change.after)):
        raise ValueError('Connector placement is not eligible')
    return CONNECT_METHOD, proto.message(
        proto.string_field(1, change.character),
        proto.string_field(2, change.socket),
        proto.string_field(3, change.after),
    )


def socket_purchase_rpc_request(change, proto):
    """Release exactly one explicitly selected locked non-root connector socket."""
    if (not isinstance(change, ConnectorChange) or not change.ready or not change.locked
            or change.before or not CHAR.fullmatch(change.character)
            or change.socket not in CONNECTOR_SOCKETS - {'S-001'}
            or not CARD.fullmatch(change.after)):
        raise ValueError('Socket purchase is not eligible')
    return PURCHASE_METHOD, proto.message(
        proto.string_field(1, change.character),
        proto.string_field(2, change.socket),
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


def _verify_balances(change, meta, before, after):
    for kind, allowed in _approved_spend(change, meta).items():
        a, b = before.get(kind), after.get(kind)
        if not isinstance(a, dict) or not isinstance(b, dict):
            return False, 'Cannot verify actual ' + kind + ' balances'
        for rid in set(a) | set(b):
            spent = a.get(rid, 0) - b.get(rid, 0)
            if spent < 0 or spent > allowed.get(rid, 0):
                return False, 'Unexpected ' + kind + ' balance change'
    return True, ''


def _verify_boards(change, before, after):
    uid, owned, old = live_state(before)
    new_uid, new_owned, new = live_state(after)
    if uid != new_uid or owned != new_owned or before.get('masterVersion') != after.get('masterVersion'):
        return 'Account, owned cards or master version changed', old, new
    if change.character not in old or change.character not in new or set(old) != set(new):
        return 'Live board list changed', old, new
    if any(new[cid] != value for cid, value in old.items() if cid != change.character):
        return 'An unrelated board changed', old, new
    return '', old, new


def verify_connector(change, meta, before, after):
    """Accept only the requested card assignment on an already active socket."""
    if change.locked:
        return False, 'Locked sockets must be purchased separately'
    issue, old, new = _verify_boards(change, before, after)
    if issue:
        return False, issue
    old_released, old_cards = old[change.character]
    released, cards = new[change.character]
    expected_cards = dict(old_cards)
    expected_cards[change.socket] = change.after
    if cards.get(change.socket) != change.after:
        return False, 'Requested connector card was not placed'
    if cards != expected_cards:
        return False, 'Unexpected connector changes on selected board'
    if released not in (old_released, old_released | {change.socket}):
        return False, 'Unexpected node unlocks or resets on selected board'
    ok, reason = _verify_balances(change, meta, before, after)
    return (True, 'Requested card is equipped in the selected socket.') if ok else (False, reason)


def verify_socket_purchase(change, meta, before, after):
    """The selected socket must appear unlocked, with no card placement or other writes."""
    if not change.locked or change.before or change.socket == 'S-001':
        return False, 'Expected an empty locked non-root socket'
    issue, old, new = _verify_boards(change, before, after)
    if issue:
        return False, issue
    old_released, old_cards = old[change.character]
    released, cards = new[change.character]
    if change.socket in old_released or change.socket in old_cards:
        return False, 'Socket was already active before the purchase'
    if change.socket not in released:
        return False, 'Selected socket was not observed in the released-node list'
    if released != old_released | {change.socket}:
        return False, 'Unexpected node unlocks or resets on selected board'
    if cards != old_cards:
        return False, 'Unexpected connector card changes during socket purchase'
    ok, reason = _verify_balances(change, meta, before, after)
    return (True, 'Selected socket is now active and empty. Select it again to equip the assigned card.') if ok else (False, reason)


def _apply_selected(profile, snapshot, meta, region, expected_uid, change, read, modify, *, purchase):
    """Recheck the reviewed snapshot, do exactly one approved RPC, then verify."""
    operation = 'ReleaseNode socket purchase' if purchase else 'ConnectNode'
    verifier = verify_socket_purchase if purchase else verify_connector
    if not change.ready or purchase != change.locked or (purchase and (change.before or change.socket == 'S-001')):
        raise ValueError('Purchase a locked socket separately; card placement requires an active socket')
    fresh = read()
    if live_state(fresh)[0] != expected_uid or not snapshot_equal(snapshot, fresh):
        raise ValueError('Account or board/balances changed since Compare; compare again before writing')
    if change not in connector_plan(profile, fresh, meta, region):
        raise ValueError('Confirmed connector operation is no longer eligible; compare again')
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
            return ConnectorResult('rejected', f'{operation} rejected ({details}); live board and balances confirmed unchanged. Compare with game before another attempt. No automatic retry.', updated)
        return ConnectorResult('uncertain', f'{operation} returned {details}; outcome uncertain. Inspect the game and compare again. No automatic retry.', updated)
    try:
        updated = read()
        ok, reason = verifier(change, meta, fresh, updated)
    except Exception:
        return ConnectorResult('uncertain', f'{operation} was sent, but verification failed. Inspect the game and compare again. No automatic retry.')
    if not ok:
        return ConnectorResult('uncertain', f'{operation} not verified: {reason}. Inspect the game and compare again. No automatic retry.', updated)
    return ConnectorResult('verified', f'{operation} verified: {reason}', updated)


def apply_connector_once(profile, snapshot, meta, region, expected_uid, change, read, modify):
    return _apply_selected(profile, snapshot, meta, region, expected_uid, change, read, modify, purchase=False)


def apply_socket_purchase(profile, snapshot, meta, region, expected_uid, change, read, modify):
    return _apply_selected(profile, snapshot, meta, region, expected_uid, change, read, modify, purchase=True)


@dataclass(frozen=True)
class ConnectorBatchResult:
    status: str
    reason: str
    data: dict | None
    applied: int
    total: int


def active_connector_batch_plan(changes):
    """Select all explicit, eligible active sockets, including replacements.

    Prefer replacing a card in its old socket before another approved socket
    requests that card, where possible. Duplicate target card IDs themselves
    are not a reason to skip an assignment. No extra detach/reset operations
    are ever generated, including for cycles.
    """
    remaining = [c for c in changes if c.ready and not c.locked]
    ordered = []
    while remaining:
        index = next((i for i, c in enumerate(remaining)
                      if not any(other.before == c.after for j, other in enumerate(remaining) if j != i)), 0)
        ordered.append(remaining.pop(index))
    return tuple(ordered)


def apply_active_connectors(profile, snapshot, meta, region, expected_uid, approved,
                            read, modify, cancelled=lambda: False, progress=lambda _: None):
    """Run each reviewed active assignment as a separate verified ConnectNode."""
    approved = tuple(approved)
    total = len(approved)
    current = snapshot
    allowed = set(active_connector_batch_plan(connector_plan(profile, snapshot, meta, region)))
    sockets = {(c.character, c.socket) for c in approved}
    if (not approved or len(sockets) != total or any(c not in allowed for c in approved)):
        raise ValueError('Invalid active connector batch; compare again')
    done = rejected = 0
    for change in active_connector_batch_plan(approved):
        if cancelled():
            return ConnectorBatchResult('cancelled',
                f'Stopped between writes; {rejected} rejected, {total-done-rejected} not attempted.',
                current, done, total)
        label = f'{meta.name(change.character)} / {change.socket}'
        current_card = change.before or 'empty'
        progress(f'{done+rejected+1}/{total} — ConnectNode: {label}: {current_card} → {change.after}')
        try:
            result = apply_connector_once(profile, current, meta, region, expected_uid,
                                          change, read, modify)
        except Exception as exc:
            return ConnectorBatchResult('uncertain',
                f'Connector batch could not revalidate {label} (' + _safe_rpc_error(exc) +
                '). Compare with game again. No automatic retry.', None, done, total)
        progress(f'{label}: {result.reason}')
        if result.status == 'verified':
            current = result.data
            done += 1
        elif result.status == 'rejected' and result.data is not None and snapshot_equal(current, result.data):
            # A definite gRPC 3 with a fresh, unchanged account read is safe to
            # skip. Never retry it or relax checks to force the assignment.
            current = result.data
            rejected += 1
            progress(f'{label}: skipped; continuing with other approved connectors.')
        else:
            return ConnectorBatchResult(result.status, result.reason, result.data, done, total)
    if rejected:
        return ConnectorBatchResult('partial',
            f'{rejected} placement(s) rejected with no observed changes; see Activity log. '
            'Compare with game before another attempt. No automatic retry.',
            current, done, total)
    return ConnectorBatchResult('verified', 'All approved active connector placements verified.',
                                current, done, total)
