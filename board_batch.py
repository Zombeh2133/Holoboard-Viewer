"""Apply a confirmed set of node differences, one verified operation at a time."""
from dataclasses import dataclass
from copy import deepcopy
from board_import import live_state, NodeBatch, MAX_NODE_BATCH, verify_batch
from board_checks import checked_plan, preflight
from board_paths import blocked_report

def key(c):
    return (c.kind,c.character,c.socket,c.before,c.after)

def node_changes(changes):
    return [c for c in changes if c.kind in ('release','reset') and c.before!=c.after]

@dataclass
class BatchResult:
    data: dict
    applied: int
    todef _apply_order(change,meta):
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


def apply_nodes(profile, snapshot, meta, region, uid, approved, read, modify,
                cancelled=lambda:False, progress=lambda *_:None, *,
                server_check=False, batch_size=10):
    """Use bounded native repeated-node RPCs, verified once per batch.

    Never retries an uncertain write. Single node writes remain available via
    batch_size=1. Each batch contains one member and one operation kind.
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
    while pending:
        if cancelled():
            return BatchResult(data,applied,total,'Cancelled between batches.')
        changes,_,_=checked_plan(profile,data,meta,region,server_check=server_check)
        actual={key(c):c for c in node_changes(changes)}
        if set(actual)!=pending:
            return BatchResult(data,applied,total,'Node differences changed unexpectedly; compare again.',True)
        ready=[c for c in actual.values() if c.ready]
        if not ready:
            lines,counts=blocked_report(profile,data,meta,actual.values())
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

        # Prefer locally proven candidates. When only uncertain paths remain,
        # send one per RPC for the game to validate.
        strict=[c for c in ready if preflight(c,meta,data,region).ready]
        candidates=strict or ready
        selected=_make_batch(profile,data,meta,region,pending,candidates,batch_size)
        batch=NodeBatch(selected[0].character,selected[0].kind,
                        tuple(c.socket for c in selected))
        progress(applied,total,batch)
        if cancelled():
            return BatchResult(data,applied,total,'Cancelled between batches.')
        try:
            modify(batch)
            updated=read()
            ok,collateral=verify_batch(batch,data,updated)
        except Exception:
            return BatchResult(data,applied,total,
                f'Batch of {len(batch.nodes)} {batch.kind} node(s) failed or verification was unavailable; outcome uncertain. Compare again. No automatic retry.',True)
        if not ok or collateral or updated.get('masterVersion')!=data.get('masterVersion'):
            return BatchResult(updated,applied,total,
                f'Batch of {len(batch.nodes)} {batch.kind} node(s) had an unexpected server result; stopped. Compare again. No automatic retry.',True)
        data=updated
        for change in selected:
            pending.remove(key(change))
        applied+=len(selected)
    return BatchResult(data,applied,total,'All confirmed node changes verified in bounded RPC batches.')
plied,total,'All confirmed node changes verified.')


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
