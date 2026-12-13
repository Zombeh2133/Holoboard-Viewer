"""Apply a confirmed set of node differences, one verified operation at a time."""
from dataclasses import dataclass
import re
from copy import deepcopy
from board_import import live_state, desired_nodes, NodeBatch, MAX_NODE_BATCH, verify_batch, plan
from board_checks import checked_plan, preflight
from board_paths import blocked_report, suggest_required_socket_unlocks, _graph, _route

def key(c):
    return (c.kind,c.character,c.socket,c.before,c.after)

def node_changes(changes):
    return [c for c in changes if c.kind in ('release','reset') and c.before!=c.after]

@dataclass
class BatchResult:
    data: dict
    applied: int
    total: int
    reason: str
    uncertain: bool=False
    profile: dict|None=None
    manual_nodes: tuple=()

@dataclass(frozen=True)
class ManualNode:
    character: str
    node: str
    operation: str
    reason: str


def manual_actions(profile, data, meta, changes, rejected=None, deferred=None):
    """Full actionable inventory of blocked requests and missing connector nodes.

    No truncation or hidden page limit. Entries are sorted and deduplicated;
    an unlisted but necessary connector gets its own explicit manual row.
    """
    rejected = rejected or {}
    deferred = deferred or {}
    changes = list(changes)
    not_ready = [change for change in changes if not change.ready]
    lines, _counts = blocked_report(profile, data, meta, not_ready)
    issues = {
        key(change): line.split(': ', 1)[-1]
        for change, line in zip(not_ready, lines)
    }
    actions = []
    for change in changes:
        identity = key(change)
        reason = (rejected.get(identity)
                  or issues.get(identity)
                  or deferred.get(identity))
        if reason:
            actions.append(ManualNode(
                change.character, change.socket,
                'Unlock' if change.kind == 'release' else 'Reset',
                reason,
            ))

    _augmented, required = suggest_required_socket_unlocks(profile, data, meta)
    represented = {(action.character, action.node) for action in actions}
    for cid, nodes in required.items():
        for socket in nodes:
            if (cid, socket) not in represented:
                actions.append(ManualNode(
                    cid, socket, 'Unlock connector',
                    'Required connector socket is locked and not in the preset. '
                    'Buy it manually in game, then Compare with game.',
                ))
    return tuple(sorted(
        actions,
        key=lambda a: (meta.name(a.character).casefold(),
                       a.character, a.operation, a.node),
    ))


def _unchanged_after_rejection(before, after):
    """Reject only safely skipped when all affected stable state is identical."""
    return (
        live_state(before) == live_state(after)
        and before.get('materials') == after.get('materials')
        and before.get('boardPoints') == after.get('boardPoints')
        and before.get('masterVersion') == after.get('masterVersion')
    )


GREEN_CUBE_ID = 'item-skill_tree_allmember-1'


def _green_cube_cost(meta, change):
    """Cost of green cubes for one known master-data skill-tree node."""
    row=meta.node(change.character,change.socket)
    if row is None:
        return 0
    return sum(int(qty) for rid,qty in row[4]
               if rid==GREEN_CUBE_ID)


def green_cube_budget(meta, data, changes):
    """Current cubes vs total cubes needed for pending desired unlocks.

    This is a planning hint, NOT a predicted balance after reset. Any
    refunds must be observed in the fresh account read after the RPC.
    """
    materials=data.get('materials')
    if not isinstance(materials,dict):
        return None
    available=materials.get(GREEN_CUBE_ID,0)
    if not isinstance(available,int) or available<0:
        return None
    needed=sum(_green_cube_cost(meta,c) for c in changes
               if c.kind=='release')
    return available,needed


def _apply_order(change,meta):
    """Stable root-out unlock and leaf-in reset preference."""
    x,y=meta.positions(change.character)[change.socket]
    distance=abs(x)+abs(y)
    return (change.kind!='release',change.character,
            distance if change.kind=='release' else -distance,change.socket)


def _simulate_change(data,change,meta):
    """Conservative local planning only; no RPC and no inferred refunds.

    Keep node prerequisites and cumulative material/point budgets consistent
    while constructing a batch. Read fresh server state after each real batch.
    """
    board=next(b for b in data['userCharacterSkillTreeList']
               if b['characterId']==change.character)
    nodes=board['releasedSkillTreeNodeGroupIds']
    if change.kind=='release':
        nodes.append(change.socket)
        row=meta.node(change.character,change.socket)
        materials=data.get('materials')
        if materials is not None:
            for item,qty in row[4]:
                materials[item]=materials.get(item,0)-int(qty)
        points=data.get('boardPoints')
        pid=meta.data.get('pointIds',{}).get(change.character)
        if points is not None and pid and row[3]:
            points[pid]=points.get(pid,0)-int(row[3])
    else:
        board['releasedSkillTreeNodeGroupIds']=[n for n in nodes if n!=change.socket]
        sockets=board['connectedSkillTreeNodeGroupIds']
        if change.socket in sockets:
            index=sockets.index(change.socket)
            sockets.pop(index)
            board['connectedSkillTreeNodeCardIds'].pop(index)


def _make_batch(profile,data,meta,region,pending,candidates,batch_size):
    """Create one same-member, same-RPC batch with sequentially safe paths.

    Game validation of uncertain paths stays one node at a time; speculative
    geometry is never used to justify adding another node to that request.
    """
    first=min(candidates,key=lambda c:_apply_order(c,meta))
    selected=[first]
    strict_first=preflight(first,meta,data,region).ready
    # Connector socket nodes are always their OWN ReleaseNode RPC.
    # The game accepts an empty socket; no connector card is placed.
    if (batch_size==1 or not strict_first or
        (first.kind=='release' and first.socket.startswith('S-'))):
        return selected
    hypothetical=deepcopy(data)
    _simulate_change(hypothetical,first,meta)
    while len(selected)<batch_size:
        changes,_,_=checked_plan(profile,hypothetical,meta,region)
        possible=[c for c in node_changes(changes)
                  if c.ready and c.character==first.character
                  and c.kind==first.kind and key(c) in pending]
        # Never combine a socket purchase with a normal node batch.
        possible=[c for c in possible
                  if not (c.kind=='release' and c.socket.startswith('S-'))]
        if not possible:
            break
        nxt=min(possible,key=lambda c:_apply_order(c,meta))
        selected.append(nxt)
        _simulate_change(hypothetical,nxt,meta)
    return selected


def _route_batch(profile,data,meta,region,pending,batch_size):
    """Plan a connected root-to-endpoint sequence, not an isolated endpoint.

    ReleaseNode accepts repeated node IDs. Include the missing nodes of the
    selected route in their dependency order, provided each is already in
    the approved preset and passes local checks on simulated preceding buys.
    Never silently purchase extra intermediate nodes outside the JSON.
    This is inferred geometry, not an authoritative cheapest-material route.
    """
    _,_,boards=live_state(data)
    desired={key(c):c for c in node_changes(plan(profile,data)[0]) if key(c) in pending}
    graphs={}
    best=None
    for target in desired.values():
        if target.kind!='release' or target.character not in boards:
            continue
        cid=target.character
        positions=meta.positions(cid)
        if cid not in graphs:
            graphs[cid]=_graph(positions,{n for n in positions if meta.node(cid,n)})
        graph=graphs[cid]
        if target.socket not in graph or 'S-001' not in graph:
            continue
        released,cards=boards[cid]
        active=released|set(cards)|{'S-001'}
        wanted=desired_nodes(profile['characters'][cid])
        route=_route(graph,active|wanted,target.socket)
        if not route:
            continue
        missing=[n for n in route if n not in active]
        # An inferred route must not authorize extra materials/node changes.
        if len(missing)<2 or any(n not in wanted for n in missing):
            continue
        hypothetical=deepcopy(data)
        selected=[]
        for n in missing[:batch_size]:
            candidate=desired.get(('release',cid,n,'Locked','Unlocked'))
            if candidate is None or not preflight(candidate,meta,hypothetical,region).ready:
                break
            selected.append(candidate)
            _simulate_change(hypothetical,candidate,meta)
        if len(selected)<2 or any(c.socket.startswith('S-') for c in selected):
            continue
        # Prefer connected batches reaching their desired endpoint, then
        # maximize the number of nodes saved per RPC. Never exceed the cap.
        score=(selected[-1].socket==target.socket,len(selected),len(route))
        if best is None or score>best[0]:
            best=(score,selected)
    return best[1] if best else None


def _safe_rpc_error(exc):
    """Expose actionable transport status without leaking tokens or payloads."""
    name=type(exc).__name__
    raw=str(exc)
    status=re.search(r'(?:http[=: ]\s*|status[=: ]\s*)([1-5]\d\d)\b',raw,re.I)
    grpc=re.search(r'grpc(?:-status|\s+status)?[=: ]\s*(\d{1,2})\b',raw,re.I)
    details=[]
    if status:details.append('HTTP '+status.group(1))
    if grpc:details.append('gRPC '+grpc.group(1))
    return name+(' ('+', '.join(details)+')' if details else '')


def apply_nodes(profile, snapshot, meta, region, uid, approved, read, modify,
                cancelled=lambda:False, progress=lambda *_:None, *,
                server_check=False, batch_size=10, auto_routes=False,
                manual_progress=lambda *_:None):
    """Use native multi-node RPC batches; optional route-first ordering.

    Importantly, the in-game GUI's automatic routing does not prove that the
    server will resolve a single endpoint in ReleaseNode. Never assume that.
    """
    if type(batch_size) is not int or not 1<=batch_size<=MAX_NODE_BATCH:
        raise ValueError(f'Batch size must be between 1 and {MAX_NODE_BATCH}')
    pending={key(c) for c in node_changes(approved)}
    total=len(pending)
    data=read()
    if live_state(data)!=live_state(snapshot) or live_state(data)[0]!=uid:
        return BatchResult(data,0,total,'Account, cards or boards changed; compare again.',True)
    if data.get('masterVersion')!=snapshot.get('masterVersion'):
        return BatchResult(data,0,total,'Master version changed; compare again.',True)
    applied=0
    rejected={}
    effective_batch_size=batch_size
    while pending:
        if cancelled():
            return BatchResult(data,applied,total,'Cancelled between verified batches.')
        # Apply All must not guess disconnected prerequisites. The optional
        # game-validation override remains useful for explicitly confirmed
        # single-node tests, but batches only send locally connected nodes.
        # This prevents gRPC INVALID_ARGUMENT on isolated outer branches
        # (e.g. Luna Y-009 before connector S-004).
        changes,_,_=checked_plan(profile,data,meta,region,server_check=False)
        actual={key(c):c for c in node_changes(changes)}
        if set(actual)!=pending:
            return BatchResult(data,applied,total,
                'Node differences changed unexpectedly; compare again.',True)
        # Skip known unsupported nodes, but continue every other eligible
        # unlock. Once no unlock remains eligible, handle independent resets.
        ready=[c for c in actual.values() if c.ready and key(c) not in rejected]
        ready_releases=[c for c in ready if c.kind=='release']
        outstanding_unlock_chars={
            c.character for c in actual.values() if c.kind=='release'
        }
        budget=green_cube_budget(
            meta,data,(c for c in actual.values() if key(c) not in rejected))
        green_shortage=bool(budget and budget[1]>budget[0])
        # Reset only green-cube nodes already marked for removal by the
        # imported preset, and only if their reset passes normal preflight.
        # This is allowed on the same Holomem as a pending unlock because
        # the local graph has already verified that it won't break the
        # remaining active board. No speculative full-board reset occurs.
        green_resets=([
            c for c in ready if c.kind=='reset' and
            _green_cube_cost(meta,c)>0
        ] if green_shortage else [])
        reset_green_first=bool(green_resets)
        deferred={
            key(c): ('Reset deferred because this Holomem still has requested '
                     'unlocks that cannot safely complete. Finish those '
                     'nodes manually, then Compare with game.')
            for c in ready if c.kind=='reset'
            and c.character in outstanding_unlock_chars
            and not (reset_green_first and c in green_resets)
        }
        ready=(
            green_resets if reset_green_first else
            ready_releases if ready_releases else
            [c for c in ready if c.kind=='reset'
             and key(c) not in deferred]
        )
        if not ready:
            actions=manual_actions(
                profile,data,meta,actual.values(),rejected,deferred
            )
            reason=(
                f'Finished eligible changes: {applied}/{total} verified; '
                f'{len(pending)} requested node(s) remaining, skipped or deferred. '
                f'{len(actions)} manual action(s) listed in Manual actions tab. '
            )
            if outstanding_unlock_chars:
                reason+='Skipped disconnected unlocks and deferred potentially unsafe resets. '
            if actions:
                reason+='Example: '+actions[0].reason+' '
            reason+='Complete those in game, then Compare with game and Apply All again.'
            return BatchResult(data,applied,total,reason,manual_nodes=actions)

        # First resolve any currently eligible connector socket purchases.
        # This is a separate ReleaseNode with exactly one S-002/3/4 ID;
        # do not send a ConnectNode or equip any card.
        socket_ready=[c for c in ready if c.kind=='release'
                      and c.socket in ('S-002','S-003','S-004')]
        if reset_green_first:
            # Restrict even the local same-member batch planner to the
            # approved green resets, not unrelated or extra removals.
            green_pending={key(c) for c in green_resets}
            selected=_make_batch(
                profile,data,meta,region,green_pending,
                green_resets,effective_batch_size)
            manual_progress(
                f'Green Cube shortage: {budget[0]:,} available vs '
                f'{budget[1]:,} needed for remaining desired unlocks. '
                'Performing a preset-approved green-node reset first; '
                'checking actual refunds after the RPC.')
        elif socket_ready:
            selected=[min(socket_ready,key=lambda c:(c.character,c.socket))]
        else:
            # Avoid accidentally reincorporating a rejected single-node
            # request into a later route/native batch.
            eligible_pending=pending-set(rejected)
            route=_route_batch(profile,data,meta,region,eligible_pending,effective_batch_size) if auto_routes else None
            if route:
                selected=route
            else:
                strict=[c for c in ready if preflight(c,meta,data,region).ready]
                selected=_make_batch(profile,data,meta,region,eligible_pending,strict or ready,effective_batch_size)
        batch=NodeBatch(selected[0].character,selected[0].kind,
                        tuple(c.socket for c in selected))
        if cancelled():
            return BatchResult(data,applied,total,'Cancelled between verified batches.')
        target=f'{batch.character}: {batch.kind} '+', '.join(batch.nodes[:5])
        if len(batch.nodes)>5:
            target+=f' (+{len(batch.nodes)-5} more)'
        try:
            modify(batch)
        except Exception as exc:
            details=_safe_rpc_error(exc)
            if 'gRPC 3' in details:
                # Explicit INVALID_ARGUMENT is sometimes a known unsupported
                # node. Verify the live board AND balances remained unchanged
                # before skipping anything. Never retry an uncertain write.
                try:
                    updated=read()
                    unchanged=_unchanged_after_rejection(data,updated)
                except Exception:
                    unchanged=False
                if not unchanged:
                    return BatchResult(data,applied,total,
                        f'RPC rejected for {target} ({details}), but the live '
                        'state could not be confirmed unchanged. Stop and '
                        'Compare with game; no automatic retry.',True)
                data=updated
                if len(batch.nodes)>1:
                    # A rejected multi-node request does not identify which
                    # node was unsupported. Switch to singles rather than
                    # incorrectly sending good nodes to the manual list.
                    effective_batch_size=1
                    manual_progress(
                        f'Rejected batch for {target} ({details}) with no '
                        'observed account changes. Checking remaining '
                        'requests individually; no batch retry.'
                    )
                    continue
                for change in selected:
                    rejected[key(change)]=(
                        f'Server rejected {change.kind} with {details}; '
                        'live board and balances were confirmed unchanged. '
                        'Complete manually in game, then Compare with game.'
                    )
                    manual_progress(
                        f'Skipped unsupported {change.kind}: '
                        f'{meta.name(change.character)} ({change.character}) / '
                        f'{change.socket}. {details}; verified no change.'
                    )
                continue
            return BatchResult(data,applied,total,
                f'RPC write failed for {target}. {details}. '
                'Outcome uncertain. Compare with game before trying again. '
                'No automatic retry.',True)
        try:
            updated=read()
        except Exception as exc:
            return BatchResult(data,applied,total,
                f'RPC was sent for {target}, but the verification read failed: '
                f'{_safe_rpc_error(exc)}. Compare with game; no automatic retry.',True)
        try:
            ok,collateral=verify_batch(batch,data,updated)
        except Exception as exc:
            return BatchResult(updated,applied,total,
                f'RPC was sent for {target}, but board verification failed: '
                f'{_safe_rpc_error(exc)}. Compare with game; no automatic retry.',True)
        if not ok or collateral or updated.get('masterVersion')!=data.get('masterVersion'):
            return BatchResult(updated,applied,total,
                f'Unexpected live board after {target}; stopped. '
                'Compare with game before continuing. No automatic retry.',True)
        if reset_green_first:
            updated_budget=green_cube_budget(meta,updated,())
            if updated_budget:
                manual_progress(
                    f'Green Cube balance after verified reset: '
                    f'{updated_budget[0]:,} (was {budget[0]:,}). '
                    'Remaining unlocks will be checked using live balances.')
            else:
                manual_progress(
                    'Green Cube balance unavailable after reset. '
                    'No refund is assumed; unsupported unlocks stay blocked.')
        data=updated
        pending.difference_update(key(c) for c in selected)
        applied+=len(selected)
        progress(applied,total,batch)
    reason=('All confirmed node changes verified using connected route batches.'
            if auto_routes else
            'All confirmed node changes verified in bounded RPC batches.')
    return BatchResult(data,applied,total,reason)


def reset_plan(profile, data, meta, region):
    """Target unlocked nodes and occupied non-root socket IDs account-wide.

    ResetNode detaches the card from a reset socket as a game-side effect.
    An occupied socket is a reset target even if missing from released IDs.
    The root S-001 is never reset.
    """
    from board_import import ResetGroup, NODE, CHAR
    _,_,boards=live_state(data)
    groups=[]
    skipped={}
    for cid,(nodes,cards) in sorted(boards.items()):
        targets=(nodes|set(cards))-{'S-001'}
        if not targets:
            continue
        if region.lower()=='jp':
            skipped[cid]='JP master data not verified'
            continue
        if not data.get('masterVersion') or data['masterVersion']!=meta.data.get('masterVersion'):
            skipped[cid]='Live master version differs; refresh metadata first'
            continue
        positions=meta.positions(cid)
        if not CHAR.fullmatch(cid) or any(not NODE.fullmatch(n) or n not in positions or not meta.node(cid,n) for n in targets):
            skipped[cid]='Unknown node or board in current metadata'
            continue
        groups.append(ResetGroup(cid,tuple(sorted(targets))))
    return groups,skipped


def reset_all_nodes(profile, snapshot, meta, region, uid, approved, read, modify,
                    cancelled=lambda:False, progress=lambda *_:None):
    """One explicit node-only reset list per live member, regardless of connectors."""
    approved=tuple(approved)
    total=sum(len(g.nodes) for g in approved)
    data=read()
    if live_state(data)!=live_state(snapshot) or live_state(data)[0]!=uid:
        return BatchResult(data,0,total,'Account, cards or boards changed; compare again.',True)
    if data.get('masterVersion')!=snapshot.get('masterVersion'):
        return BatchResult(data,0,total,'Master version changed; compare again.',True)
    planned,blocked=reset_plan(profile,data,meta,region)
    if tuple(planned)!=approved:
        return BatchResult(data,0,total,'Reset targets changed; compare again.',True)
    applied=0
    for group in approved:
        if cancelled():
            return BatchResult(data,applied,total,'Reset cancelled between boards.')
        progress(applied,total,group)
        if cancelled():
            return BatchResult(data,applied,total,'Reset cancelled between boards.')
        old_uid,owned,boards=live_state(data)
        nodes,cards=boards[group.character]
        try:
            modify(group)
            updated=read()
            new_uid,new_owned,new_boards=live_state(updated)
        except Exception:
            return BatchResult(data,applied,total,'Reset or verification failed; outcome uncertain. Compare again.',True)
        actual=new_boards.get(group.character)
        if actual is None:
            return BatchResult(updated,applied,total,'Board missing after reset; stopped. Compare again.',True)
        actual_nodes,actual_cards=actual
        # The observed ResetNode behavior clears both the node and any card
        # on each targeted socket. Require that full effect; never silently
        # treat a still-equipped target as a successful reset.
        expected_cards={socket:card for socket,card in cards.items()
                        if socket not in group.nodes}
        expected=dict(boards)
        expected[group.character]=(nodes-set(group.nodes),expected_cards)
        if (new_uid!=old_uid or new_owned!=owned or new_boards!=expected
            or updated.get('masterVersion')!=data.get('masterVersion')):
            return BatchResult(updated,applied,total,'Unexpected reset result; stopped. Compare again.',True)
        data=updated
        applied+=len(group.nodes)
    reason='All approved node/socket resets and connector detachments verified. Original preset comparison refreshed.'
    if blocked:
        reason+=' '+str(len(blocked))+' board(s) skipped due to metadata or region checks.'
    remaining=[f'{cid}/{socket}' for cid,(_,cards) in live_state(data)[2].items()
               for socket in sorted(cards) if socket!='S-001']
    if remaining:
        preview=', '.join(remaining[:8])
        if len(remaining)>8:preview+=f' (+{len(remaining)-8} more)'
        reason+=f' {len(remaining)} equipped non-root connector(s) remain; remove manually in game: {preview}.'
    return BatchResult(data,applied,total,reason)
