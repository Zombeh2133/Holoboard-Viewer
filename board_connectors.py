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


def connector_eligible_card(meta, card):
    """The master Card row must explicitly define a skill-tree connect effect."""
    row = meta.data.get('cards', {}).get(card)
    # metadata_refresh stores bool(skillTreeConnectEffectId) in slot 2.
    return isinstance(row, (list, tuple)) and len(row) >= 3 and row[2] is True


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
            elif not connector_eligible_card(meta, target):
                issue = 'Requested card has no connector effect in current metadata'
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


@dataclass(frozen=True)
class ConnectorDetach:
    character: str
    socket: str
    before: str


def connector_rpc_request(change, proto):
    """The exact three scalar fields from SkillTreeConnectNodeRequest."""
    if isinstance(change, ConnectorDetach):
        # Controlled removal test: omit/encode an empty card_id. Do not call
        # ResetNode, which can lock the socket and remove its board path.
        if not (CHAR.fullmatch(change.character) and change.socket in CONNECTOR_SOCKETS
                and CARD.fullmatch(change.before)):
            raise ValueError('Invalid connector removal request')
        return CONNECT_METHOD, proto.message(proto.string_field(1,change.character),
            proto.string_field(2,change.socket),proto.string_field(3,''))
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


def connector_detach_eligible(change, data, meta, region):
    """Only an explicitly occupied, recognized, active socket may be cleared."""
    if (region not in ('us','as') or change.locked or change.after
            or not CHAR.fullmatch(change.character) or change.socket not in CONNECTOR_SOCKETS
            or not CARD.fullmatch(change.before) or not connector_eligible_card(meta,change.before)
            or data.get('masterVersion') != meta.data.get('masterVersion')
            or not data.get('masterVersion')
            or not all(isinstance(data.get(k),dict) for k in ('materials','boardPoints'))):
        return False
    _,owned,boards=live_state(data)
    if change.character not in boards or change.before not in owned:
        return False
    released,cards=boards[change.character]
    pos=meta.positions(change.character)
    return (cards.get(change.socket)==change.before and change.socket in pos
            and bool(meta.node(change.character,change.socket))
            and (set(released)|set(cards)|{'S-001'}) <= set(pos))


def verify_connector_detach(change, meta, before, after):
    """Verify the card is removed and the socket stays unlocked, without spending."""
    issue,old,new=_verify_boards(change,before,after)
    if issue:
        return False,issue
    old_released,old_cards=old[change.character]
    released,cards=new[change.character]
    if old_cards.get(change.socket)!=change.before or change.after or change.locked:
        return False,'Expected the approved occupied source socket'
    expected=dict(old_cards)
    del expected[change.socket]
    if cards!=expected:
        return False,'Requested card was not removed or an unrelated card changed'
    if released not in (old_released,old_released|{change.socket}):
        return False,'Node unlocks changed during card removal'
    if change.socket!='S-001' and change.socket not in released:
        return False,'Source socket no longer explicitly active after removal'
    ok,reason=_verify_balances(change,meta,before,after)
    return (True,'Card removed; source socket still active and balances unchanged.') if ok else (False,reason)


def apply_connector_detach(snapshot,meta,region,expected_uid,change,read,modify):
    """One confirmed, experimental empty-card ConnectNode, with readback."""
    fresh=read()
    if live_state(fresh)[0]!=expected_uid or not snapshot_equal(snapshot,fresh):
        raise ValueError('Account or board/balances changed since Compare')
    if not connector_detach_eligible(change,fresh,meta,region):
        raise ValueError('Confirmed connector removal is no longer eligible')
    try:
        modify(ConnectorDetach(change.character,change.socket,change.before))
    except Exception as exc:
        details=_safe_rpc_error(exc)
        try:
            updated=read()
            unchanged=snapshot_equal(fresh,updated)
        except Exception:
            updated,unchanged=None,False
        if 'gRPC 3' in details and unchanged:
            return ConnectorResult('rejected',f'Empty-card ConnectNode rejected ({details}); live board and balances unchanged. No automatic retry.',updated)
        return ConnectorResult('uncertain',f'Connector removal returned {details}; inspect game and compare again. No automatic retry.',updated)
    try:
        updated=read()
        ok,reason=verify_connector_detach(change,meta,fresh,updated)
    except Exception:
        return ConnectorResult('uncertain','Connector removal sent, but verification failed. Inspect the game and compare again.')
    return ConnectorResult('verified' if ok else 'uncertain',
        ('Connector removal verified: ' if ok else 'Connector removal not verified: ')+reason,updated)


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


@dataclass(frozen=True)
class TransferStep:
    change: ConnectorChange
    temporary: bool = False
    detach: bool = False

    @property
    def kind(self):
        return "remove" if self.detach else ("temporary" if self.temporary else "final")


@dataclass(frozen=True)
class TransferPlan:
    steps: tuple = ()
    blocked: tuple = ()

    @property
    def total(self):
        return sum(step.kind=="final" for step in self.steps)


def connector_transfer_plan(profile, data, meta, region):
    """Plan only free-card assignments; break approved cycles with an unused owned card.

    An unrequested source socket may be cleared only to free a unique requested card.
    Never clear a socket with an explicit JSON target.
    Assumes exclusive card use, consistent with observed occupied-card rejections.
    A complete cycle must be plannable before any temporary step is authorized.
    """
    _, owned, boards = live_state(data)
    equipped = {(cid, socket): card for cid, (_, cards) in boards.items()
                for socket, card in cards.items()}
    requested = {}
    for cid, board in profile['characters'].items():
        for socket, card in board.get('connectCards', {}).items():
            requested[cid, socket] = CARD_ALIASES.get(card, card)

    changes = connector_plan(profile, data, meta, region)
    blocked = []
    pending = {}
    for c in changes:
        key = (c.character, c.socket)
        if c.locked or not c.ready:
            blocked.append((c, c.issue or 'Locked socket; purchase manually first'))
        elif sum(v == c.after for v in requested.values()) > 1:
            blocked.append((c, 'Duplicate target card in JSON; exclusive transfer cannot satisfy both'))
        else:
            pending[key] = c

    def holders(card):
        return {k for k,v in equipped.items() if v == card}

    def external_detach(key):
        if key in requested:
            return None
        card=equipped.get(key,'')
        change=ConnectorChange(key[0],key[1],card,'',False)
        return change if connector_detach_eligible(change,data,meta,region) else None

    # Protect explicitly requested sources that cannot be changed, or any
    # source that fails connector-removal preflight.
    while True:
        bad = [(k,c) for k,c in pending.items()
               if any(not external_detach(holder) for holder in holders(c.after)-set(pending))]
        if not bad:
            break
        for k,c in bad:
            blocked.append((c, 'Requested card is equipped in a protected or ineligible source socket'))
            del pending[k]

    spare_cards = sorted(c for c in owned - set(equipped.values()) - set(requested.values())
                         if CARD.fullmatch(c) and connector_eligible_card(meta,c))
    steps = []
    temporary = set()
    # Keep a checkpoint where all temporary placements have been restored.
    safe_count = 0
    safe_pending = dict(pending)
    while pending:
        # Prefer already-free cards before attempting an experimental removal.
        ready = next((k for k,c in pending.items() if not holders(c.after)), None)
        if ready is None:
            ready = next((k for k,c in pending.items()
                          if holders(c.after) and not (holders(c.after)&set(pending))
                          and all(external_detach(h) for h in holders(c.after))),None)
        if ready is not None:
            c = pending.pop(ready)
            # Each removal is immediately followed by its destination
            # assignment; no bulk clearing of unrelated cards.
            for holder in sorted(holders(c.after)):
                detach=external_detach(holder)
                if detach is None:
                    raise ValueError('Unexpected protected source in transfer plan')
                steps.append(TransferStep(detach,detach=True))
                del equipped[holder]
            steps.append(TransferStep(replace(c,before=equipped.get(ready,''))))
            equipped[ready] = c.after
            temporary.discard(ready)
            if not temporary:
                safe_count = len(steps)
                safe_pending = dict(pending)
            continue

        # All remaining targets are occupied. Break one cycle without ever
        # touching a non-target socket or reusing an already equipped spare.
        spare = next((card for card in spare_cards if not holders(card)), None)
        needed = {c.after for c in pending.values()}
        key = next((k for k in pending if k not in temporary
                    and equipped.get(k) in needed
                    and equipped.get(k) != pending[k].after), None)
        if spare is None or key is None:
            # Never authorize a temporary placement with no planned final
            # restoration. Retain only the last completed independent sequence.
            steps = steps[:safe_count]
            blocked.extend((c, 'Transfer cycle needs an unused owned card with a connector effect or manual resolution')
                           for c in safe_pending.values())
            break
        c = pending[key]
        steps.append(TransferStep(replace(c,before=equipped.get(key,''),after=spare),True))
        equipped[key] = spare
        temporary.add(key)
    return TransferPlan(tuple(steps),tuple(blocked))


def apply_connector_transfers(profile, snapshot, meta, region, expected_uid, approved,
                              read, modify, cancelled=lambda: False, progress=lambda _: None):
    """Execute the exact reviewed plan; stop on any failure, never auto-rollback."""
    if not approved.steps or approved != connector_transfer_plan(profile,snapshot,meta,region):
        raise ValueError('Invalid transfer plan; compare again')
    current = snapshot
    done = 0
    temporary = {}
    removed = {}
    final_targets = {(step.change.character,step.change.socket):step.change.after
                     for step in approved.steps if step.kind=="final"}

    def stopped(status, reason, data):
        if temporary:
            warning = '; '.join(f'{meta.name(cid)} / {socket}: temporary {card}, intended {final_targets[cid,socket]}'
                                for (cid,socket),card in temporary.items())
            reason += ' Temporary card may remain equipped: '+warning+'. Inspect and compare before continuing.'
        if removed:
            warning = '; '.join(f'{meta.name(cid)} / {socket}: {card}'
                                for (cid,socket),card in removed.items())
            reason += ' Source socket may remain empty before transfer: '+warning+'. Inspect and compare before continuing.'
        if (temporary or removed) and status=='cancelled':
            status='partial'
        return ConnectorBatchResult(status,reason,data,done,approved.total)

    for i,step in enumerate(approved.steps,1):
        if cancelled():
            return stopped('cancelled','Stopped between verified transfer writes.',current)
        c = step.change
        key = (c.character,c.socket)
        label = f'{meta.name(c.character)} / {c.socket}'
        progress(f'{i}/{len(approved.steps)} — {step.kind.title()}: '
                 f'{label}: {c.before or "empty"} → {c.after or "empty"}')
        if step.detach:
            removed[key]=c.before
            try:
                result=apply_connector_detach(current,meta,region,expected_uid,c,read,modify)
            except Exception as exc:
                return stopped('uncertain',f'{label}: removal validation failed ({_safe_rpc_error(exc)}). Compare again.',None)
        else:
            # The narrow temporary profile authorizes only this exact planned card.
            if any(c.after in cards.values() for _,cards in live_state(current)[2].values()):
                return stopped('uncertain',f'{label}: requested card is no longer free. Compare again.',None)
            one = {'characters':{c.character:{'selectedNodeIds':[], 'connectCards':{c.socket:c.after}}}}
            if step.temporary:
                temporary[key] = c.after
            try:
                result = apply_connector_once(one,current,meta,region,expected_uid,c,read,modify)
            except Exception as exc:
                return stopped('uncertain',f'{label}: transfer validation failed ({_safe_rpc_error(exc)}). Compare again.',None)
        progress(f'{label}: {result.reason}')
        if result.status != 'verified':
            if result.status=='rejected':
                if step.temporary:temporary.pop(key,None)
                if step.detach:removed.pop(key,None)
            return stopped(result.status,result.reason,result.data)
        current = result.data
        if step.kind=='final':
            temporary.pop(key,None)
            removed={k:v for k,v in removed.items() if v!=c.after}
            done += 1
    if temporary or removed:
        return stopped('uncertain','Transfer plan ended before all intended cards were equipped.',current)
    return ConnectorBatchResult('verified',
        f'All {done} planned assignments verified; {len(approved.blocked)} blocked assignments remain. No temporary cards remain.',
        current,done,approved.total)
