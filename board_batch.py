"""Apply a confirmed set of node differences, one verified operation at a time."""
from dataclasses import dataclass
import re
from copy import deepcopy
from board_import import live_state, desired_nodes, NodeBatch, MAX_NODE_BATCH, verify_batch, plan
from board_checks import checked_plan, preflight
from board_paths import blocked_report, _graph, _route, required_locked_socket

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


def later_target_candidate(profile,data,meta,region,pending,attempted=frozenset()):
    """Pick a deep desired node behind a locked mandatory connector.

    This requests an ordinary ReleaseNode on the target, not on S-004.
    It is intentionally experimental: game-UI auto-routing is not
    established to work identically through this RPC.
    """
    _,_,boards=live_state(data)
    choices=[]
    for change in node_changes(plan(profile,data)[0]):
        if change.kind!='release' or key(change) not in pending:
            continue
        cid=change.character
        if cid not in boards or change.socket.startswith('S-'):
            continue
        socket=required_locked_socket(data,meta,cid,change.socket)
        if not socket or (cid,socket) in attempted:
            continue
        if not preflight(change,meta,data,region,
                         server_check=True,remote_target=True).ready:
            continue
        positions=meta.positions(cid)
        graph=_graph(positions,{n for n in positions if meta.node(cid,n)})
        if socket not in graph or change.socket not in graph:
            continue
        released,cards=boards[cid]
        wanted=desired_nodes(profile['characters'][cid])
        route=_route(graph,released|set(cards)|wanted|{socket},
                     change.socket)
        if not route or socket not in route:
            continue
        # Prefer a farther endpoint along the missing branch, with
        # more requested nodes on a plausible route to it.
        distance=route.index(change.socket)-route.index(socket)
        coverage=len(set(route)&wanted)
        choices.append(((distance,coverage,len(route),cid,change.socket),change,socket))
    if not choices:
        return None
    _,change,socket=max(choices,key=lambda item:item[0])
    return change,socket


def verify_later_target(batch,socket,before,after,meta,profile):
    """Verify target and missing connector were both unlocked, plus route nodes.

    All new nodes must be in known master data and connected to the old
    root component. No unrelated boards, equipped cards or released
    nodes can change. Return additional nodes outside the JSON.
    """
    before_uid,before_owned,old=live_state(before)
    after_uid,after_owned,new=live_state(after)
    if (before_uid!=after_uid or before_owned!=after_owned
        or set(old)!=set(new)):
        return False,set(),set(),'User, inventory, or board list changed'
    cid=batch.character
    if batch.kind!='release' or len(batch.nodes)!=1 or cid not in old:
        return False,set(),set(),'Invalid later-node probe'
    if any(old[k]!=new[k] for k in old if k!=cid):
        return False,set(),set(),'An unrelated Holomem board changed'
    old_nodes,old_cards=old[cid]
    new_nodes,new_cards=new[cid]
    added=new_nodes-old_nodes
    if (new_cards!=old_cards or old_nodes-new_nodes):
        return False,set(),set(),'Equipped cards changed or existing nodes were removed'
    if not batch.nodes[0] in added:
        return False,set(),set(),'Target node was not unlocked'
    if socket not in new_nodes and socket not in new_cards:
        return False,set(),set(),'Required connector socket was not unlocked'
    if len(added)>120:
        return False,set(),set(),'Unexpectedly many nodes were unlocked'
    positions=meta.positions(cid)
    valid={n for n in positions if meta.node(cid,n)}
    if not added <= valid:
        return False,set(),set(),'Unknown nodes unlocked by server'
    from board_checks import reachable
    connected=reachable(positions,old_nodes|set(old_cards)|added|{'S-001'})
    if not added <= connected:
        return False,set(),set(),'New path nodes are not connected in known board geometry'
    outside=added-desired_nodes(profile['characters'][cid])
    return True,added,outside,''


def apply_nodes(profile, snapshot, meta, region, uid, approved, read, modify,
                cancelled=lambda:False, progress=lambda *_:None, *,
                server_check=False, batch_size=10, auto_routes=False,
                later_node_probe=False):
    """Use native multi-node RPC batches; optional route-first ordering.

    Importantly, the in-game GUI's automatic routing does not prove that the
    server will resolve a single endpoint in ReleaseNode. Never assume that.
    """
    if type(batch_size) is not int or not 1<=batch_size<=MAX_NODE_BATCH:
        raise ValueError(f'Batch size must be between 1 and {MAX_NODE_BATCH}')
    pending={key(c) for c in node_changes(approved)}
    total=len(pending)
    working_profile=deepcopy(profile) if later_node_probe else profile
    probed_branches=set()
    extra_route_nodes={}
    data=read()
    if live_state(data)!=live_state(snapshot) or live_state(data)[0]!=uid:
        return BatchResult(data,0,total,'Account, cards or boards changed; compare again.',True)
    if data.get('masterVersion')!=snapshot.get('masterVersion'):
        return BatchResult(data,0,total,'Master version changed; compare again.',True)
    applied=0
    while pending:
        if cancelled():
            return BatchResult(data,applied,total,'Cancelled between verified batches.')
        # Exactly one speculative request per Apply All invocation; if it
        # succeeds, resume normal connected batches. A second missing socket
        # requires another explicit confirmation in a new run.
        if later_node_probe and not probed_branches:
            candidate=later_target_candidate(
                working_profile,data,meta,region,pending,probed_branches)
            if candidate:
                remote,socket=candidate
                probed_branches.add((remote.character,socket))
                target_batch=NodeBatch(remote.character,'release',(remote.socket,))
                try:
                    modify(target_batch)
                except Exception as exc:
                    return BatchResult(
                        data,applied,total,
                        f'Experimental later-node RPC rejected for '
                        f'{remote.character}/{remote.socket} behind {socket}: '
                        f'{_safe_rpc_error(exc)}. The in-game auto-route may '
                        'not be supported by this RPC. Compare with game; '
                        'no automatic retry.',True,profile=working_profile)
                try:
                    updated=read()
                except Exception as exc:
                    return BatchResult(
                        data,applied,total,
                        f'Experimental later-node RPC was sent, but readback '
                        f'failed: {_safe_rpc_error(exc)}. Compare again; '
                        'no automatic retry.',True,profile=working_profile)
                try:
                    ok,added,extras,problem=verify_later_target(
                        target_batch,socket,data,updated,meta,working_profile)
                except Exception as exc:
                    return BatchResult(
                        updated,applied,total,
                        f'Experimental later-node verification raised '
                        f'{_safe_rpc_error(exc)}. Compare again; no retry.',
                        True,profile=working_profile)
                if (not ok or
                    updated.get('masterVersion')!=data.get('masterVersion')):
                    return BatchResult(
                        updated,applied,total,
                        f'Experimental later-node result unexpected for '
                        f'{remote.character}/{remote.socket}: '
                        f'{problem or "master version changed"}. Compare '
                        'again; no automatic retry.',True,profile=working_profile)
                if extras:
                    board=working_profile['characters'][remote.character]
                    board['selectedNodeIds']=sorted(
                        set(board['selectedNodeIds'])|extras)
                    extra_route_nodes.setdefault(remote.character,set()).update(extras)
                fulfilled={k for k in pending
                           if k[0]=='release' and
                           k[1]==remote.character and k[2] in added}
                pending.difference_update(fulfilled)
                applied+=len(fulfilled)
                data=updated
                progress(applied,total,target_batch)
                continue
        # Apply All must not guess disconnected prerequisites. The optional
        # game-validation override remains useful for explicitly confirmed
        # single-node tests, but batches only send locally connected nodes.
        # This prevents gRPC INVALID_ARGUMENT on isolated outer branches
        # (e.g. Luna Y-009 before connector S-004).
        changes,_,_=checked_plan(working_profile,data,meta,region,server_check=False)
        actual={key(c):c for c in node_changes(changes)}
        if set(actual)!=pending:
            return BatchResult(data,applied,total,
                'Node differences changed unexpectedly; compare again.',True)
        ready=[c for c in actual.values() if c.ready]
        outstanding_unlocks=any(c.kind=='release' for c in actual.values())
        if outstanding_unlocks:
            # Do not reset unrelated connectors while still trying to
            # establish a path needed by unfinished node unlocks.
            ready=[c for c in ready if c.kind=='release']
        if not ready:
            lines,counts=blocked_report(working_profile,data,meta,actual.values())
            summary=[]
            if counts['missing_path']:
                summary.append(f"{counts['missing_path']} have possible missing path nodes in JSON")
            if counts['waiting_or_uncertain']:
                summary.append(f"{counts['waiting_or_uncertain']} have uncertain local paths")
            if counts['other']:
                summary.append(f"{counts['other']} have level, resource or other blockers")
            reason=f"Finished eligible changes. {len(pending)} node(s) remaining."
            if outstanding_unlocks:
                reason+=' Apply All did not send disconnected unlocks or unrelated resets.'
            if summary:
                reason+=' '+('; '.join(summary))+'.'
            if counts['missing_path']:
                reason+=' Enable Add missing path nodes for an explicitly confirmed bridge plan.'
            elif counts['waiting_or_uncertain'] and not server_check:
                reason+=' Optional game path validation may help.'
            if lines:
                reason+=' Example: '+lines[0]
            if extra_route_nodes:
                count=sum(len(nodes) for nodes in extra_route_nodes.values())
                reason+=f' {count} extra route node(s) retained in this session only.'
            return BatchResult(data,applied,total,reason,
                               profile=working_profile if later_node_probe else None)

        # First resolve any currently eligible connector socket purchases.
        # This is a separate ReleaseNode with exactly one S-002/3/4 ID;
        # do not send a ConnectNode or equip any card.
        socket_ready=[c for c in ready if c.kind=='release'
                      and c.socket in ('S-002','S-003','S-004')]
        if socket_ready:
            selected=[min(socket_ready,key=lambda c:(c.character,c.socket))]
        else:
            route=_route_batch(working_profile,data,meta,region,pending,batch_size) if auto_routes else None
            if route:
                selected=route
            else:
                strict=[c for c in ready if preflight(c,meta,data,region).ready]
                selected=_make_batch(working_profile,data,meta,region,pending,strict or ready,batch_size)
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
            note=(' INVALID_ARGUMENT: the node list or a prerequisite may be invalid.'
                  if 'gRPC 3' in details else '')
            return BatchResult(data,applied,total,
                f'RPC write failed for {target}. {details}.{note} '
                'No result was verified. The server might have applied changes; '
                'Compare with game before trying again. No automatic retry.',True)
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
        data=updated
        pending.difference_update(key(c) for c in selected)
        applied+=len(selected)
        progress(applied,total,batch)
    reason=('All confirmed node changes verified using connected route batches.'
            if auto_routes else
            'All confirmed node changes verified in bounded RPC batches.')
    if extra_route_nodes:
        count=sum(len(nodes) for nodes in extra_route_nodes.values())
        reason+=(f' Game-selected paths unlocked {count} extra node(s) '
                 'outside the JSON. They are retained for this session '
                 'only; re-export your preset to preserve them.')
    return BatchResult(data,applied,total,reason,
                       profile=working_profile if later_node_probe else None)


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
