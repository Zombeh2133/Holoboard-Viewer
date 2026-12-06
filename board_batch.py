"""Apply a confirmed set of node differences, one verified operation at a time."""
from dataclasses import dataclass
from copy import deepcopy
from board_import import live_state, desired_nodes, NodeBatch, MAX_NODE_BATCH, verify_batch
from board_checks import checked_plan, preflight
from board_paths import blocked_report, _graph, _route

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
    if batch_size==1 or not strict_first:
        return selected
    hypothetical=deepcopy(data)
    _simulate_change(hypothetical,first,meta)
    while len(selected)<batch_size:
        changes,_,_=checked_plan(profile,hypothetical,meta,region)
        possible=[c for c in node_changes(changes)
                  if c.ready and c.character==first.character
                  and c.kind==first.kind and key(c) in pending]
        if not possible:
            break
        nxt=min(possible,key=lambda c:_apply_order(c,meta))
        selected.append(nxt)
        _simulate_change(hypothetical,nxt,meta)
    return selected


def _route_endpoint(profile,data,meta,region,pending):
    """Select a distant desired target likely to backfill several desired nodes.

    Heuristic only: the server, not our grid graph, chooses the cheapest route.
    Never use a guessed path as the expected actual server result.
    """
    from board_import import plan
    changes=checked_plan(profile,data,meta,region,server_check=True)[0]
    candidates=[c for c in node_changes(changes)
                if c.kind=='release' and c.ready and key(c) in pending]
    if not candidates:
        return None
    _,_,boards=live_state(data)
    graphs={}
    ranked=[]
    for c in candidates:
        cid=c.character
        if cid not in graphs:
            positions=meta.positions(cid)
            graphs[cid]=_graph(positions,{n for n in positions if meta.node(cid,n)})
        graph=graphs[cid]
        if c.socket not in graph or 'S-001' not in graph:
            continue
        selected=desired_nodes(profile['characters'][cid])
        released,cards=boards[cid]
        active=released|set(cards)
        path=_route(graph,selected|active,c.socket)
        if not path:
            continue
        coverage=sum(('release',cid,n,'Locked','Unlocked') in pending for n in path)
        # More covered desired nodes means potentially fewer RPCs. Use depth
        # only to choose between routes of equal coverage.
        ranked.append((coverage,len(path),cid,c.socket,c))
    if not ranked:
        return None
    return max(ranked,key=lambda p:p[:4])[-1]


def _verify_route_unlock(batch,before,after,meta,profile):
    """Check all game-created unlocks on a single board, including path nodes.

    The game can purchase intermediate nodes to reach a distant node.
    Only accept additional known grid nodes reachable along the resulting
    board's connected root component; never accept unrelated changes.
    """
    uid,owned,old=live_state(before)
    other_uid,other_owned,new=live_state(after)
    if uid!=other_uid or owned!=other_owned or set(old)!=set(new):
        return False,set(),set(),'User, inventory, or board list changed'
    cid=batch.character
    if batch.kind!='release' or len(batch.nodes)!=1 or cid not in old:
        return False,set(),set(),'Invalid automatic route request'
    old_nodes,old_cards=old[cid]
    new_nodes,new_cards=new[cid]
    if old_cards!=new_cards or any(new[x]!=old[x] for x in old if x!=cid):
        return False,set(),set(),'Unrequested connector or other Holomem change'
    target=batch.nodes[0]
    added=new_nodes-old_nodes
    removed=old_nodes-new_nodes
    if len(added)>60:
        return False,set(),set(),'Auto-route changed over 60 nodes in one request'
    if removed or target not in added:
        return False,set(),set(),'Target not unlocked or previously unlocked nodes were removed'
    positions=meta.positions(cid)
    valid={n for n in positions if meta.node(cid,n)}
    if not added <= valid:
        return False,set(),set(),'Game unlocked nodes unknown to current metadata'
    # The geometry is only a conservative sanity check. If the game route
    # cannot be represented, stop safely and require a fresh comparison.
    graph=_graph(positions,valid)
    active=old_nodes|set(old_cards)|{'S-001'}
    from board_checks import reachable
    root_component=reachable(positions,active|added)
    if target not in root_component or not added <= root_component:
        return False,set(),set(),'Auto-route additions cannot be verified on the known board grid'
    wanted=desired_nodes(profile['characters'][cid])
    extra=added-wanted
    if extra:
        # Only accept unrequested nodes lying on a root-to-target path
        # through nodes confirmed active in the actual server response.
        # The local grid cannot prove the server's chosen material route;
        # ambiguous or unexpected extra branches require a fresh compare.
        witness=_route(graph,active|added,target)
        if not witness or not extra <= set(witness):
            return False,set(),set(),'Extra nodes were not on a verifiable route to the requested target'
    return True,added,extra,''


def apply_nodes(profile, snapshot, meta, region, uid, approved, read, modify,
                cancelled=lambda:False, progress=lambda *_:None, *,
                server_check=False, batch_size=10, auto_routes=False):
    """Use native batches, or optional target-first game-route unlocks.

    Game-route mode sends one distant endpoint at a time; the server may
    unlock intermediate nodes. Verify each response and skip all newly
    fulfilled targets. Uncertain writes are never retried.
    """
    if type(batch_size) is not int or not 1<=batch_size<=MAX_NODE_BATCH:
        raise ValueError(f'Batch size must be between 1 and {MAX_NODE_BATCH}')
    pending={key(c) for c in node_changes(approved)}
    total=len(pending)
    working_profile=deepcopy(profile) if auto_routes else profile
    extras_by_member={}
    data=read()
    if live_state(data)!=live_state(snapshot) or live_state(data)[0]!=uid:
        return BatchResult(data,0,total,'Account, cards or boards changed; compare again.',True)
    if data.get('masterVersion')!=snapshot.get('masterVersion'):
        return BatchResult(data,0,total,'Master version changed; compare again.',True)
    applied=0
    while pending:
        if cancelled():
            return BatchResult(data,applied,total,'Cancelled between batches.')
        changes,_,_=checked_plan(working_profile,data,meta,region,
                                server_check=server_check or auto_routes)
        actual={key(c):c for c in node_changes(changes)}
        if set(actual)!=pending:
            return BatchResult(data,applied,total,'Node differences changed unexpectedly; compare again.',True)
        ready=[c for c in actual.values() if c.ready]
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
            if summary:
                reason+=' '+('; '.join(summary))+'.'
            if counts['missing_path']:
                reason+=' Enable Add missing path nodes for an explicitly confirmed bridge plan.'
            elif counts['waiting_or_uncertain'] and not server_check:
                reason+=' Optional game path validation may help.'
            if lines:
                reason+=' Example: '+lines[0]
            return BatchResult(data,applied,total,reason)

        # In route mode the game itself chooses and buys the cheapest path
        # to a distant endpoint. Never send multiple guessed endpoints in one
        # RPC; verify its actual new nodes before choosing the next one.
        endpoint=_route_endpoint(working_profile,data,meta,region,pending) if auto_routes else None
        if endpoint:
            selected=[endpoint]
            batch=NodeBatch(endpoint.character,'release',(endpoint.socket,))
        else:
            strict=[c for c in ready if preflight(c,meta,data,region).ready]
            candidates=strict or ready
            selected=_make_batch(working_profile,data,meta,region,pending,candidates,batch_size)
            batch=NodeBatch(selected[0].character,selected[0].kind,
                            tuple(c.socket for c in selected))
        if cancelled():
            return BatchResult(data,applied,total,'Cancelled between batches.',profile=working_profile)
        try:
            modify(batch)
            updated=read()
            if endpoint:
                ok,added,extra,problem=_verify_route_unlock(
                    batch,data,updated,meta,working_profile)
            else:
                ok,collateral=verify_batch(batch,data,updated)
                added=set(batch.nodes) if batch.kind=='release' else set()
                extra=set()
                problem='Unexpected additional board or connector change' if collateral else ''
        except Exception:
            return BatchResult(data,applied,total,
                f'Batch of {len(batch.nodes)} {batch.kind} node(s) failed or verification was unavailable; outcome uncertain. Compare again. No automatic retry.',True)
        if not ok or updated.get('masterVersion')!=data.get('masterVersion'):
            return BatchResult(updated,applied,total,
                f'Batch {batch.kind} {batch.character}/{", ".join(batch.nodes)} had an unexpected server result: {problem or "master version changed"}. Stopped; compare again. No automatic retry.',True)
        if endpoint:
            cid=batch.character
            # The server may choose a path not contained in the JSON.
            # Keep verified extra route nodes in this session so that the
            # next comparison does not accidentally reset them.
            if extra:
                current=set(working_profile['characters'][cid]['selectedNodeIds'])
                working_profile['characters'][cid]['selectedNodeIds']=sorted(current|extra)
                extras_by_member.setdefault(cid,set()).update(extra)
            fulfilled={('release',cid,n,'Locked','Unlocked')
                       for n in added} & pending
        else:
            fulfilled={key(c) for c in selected}
        data=updated
        pending.difference_update(fulfilled)
        applied+=len(fulfilled)
        progress(applied,total,batch)
    if extras_by_member:
        count=sum(len(nodes) for nodes in extras_by_member.values())
        reason=(f'All confirmed node changes verified. Game auto-routes purchased '
                f'{count} additional connector/path node(s) not in the JSON; '
                'kept in this session only. Re-export the preset to retain them.')
    elif auto_routes:
        reason='All confirmed node changes verified using game-selected routes and bounded RPC batches.'
    else:
        reason='All confirmed node changes verified in bounded RPC batches.'
    return BatchResult(data,applied,total,reason,profile=working_profile if auto_routes else None)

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
