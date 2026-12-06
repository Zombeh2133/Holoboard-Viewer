"""Apply a confirmed set of node differences, one verified operation at a time."""
from dataclasses import dataclass
from board_import import live_state, verify_change
from board_checks import checked_plan, preflight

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

def apply_nodes(profile, snapshot, meta, region, uid, approved, read, modify,
                cancelled=lambda:False, progress=lambda *_:None, *, server_check=False):
    """No connector writes, no retries, no unconfirmed operations."""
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
            return BatchResult(data,applied,total,'Cancelled between operations.')
        changes,_,_=checked_plan(profile,data,meta,region,server_check=server_check)
        actual={key(c):c for c in node_changes(changes)}
        if set(actual)!=pending:
            return BatchResult(data,applied,total,'Node differences changed unexpectedly; compare again.',True)
        ready=[c for c in actual.values() if c.ready]
        if not ready:
            reasons=sorted({c.issue for c in actual.values() if c.issue})
            return BatchResult(data,applied,total,'Remaining nodes blocked: '+'; '.join(reasons))
        # Prefer eligible unlocks; resets can make points available when unlocks are blocked.
        strict=[c for c in ready if preflight(c,meta,data,region).ready]
        # Prefer locally proven paths; only ask the game about uncertain paths after those are exhausted.
        candidates=strict or ready
        def order(v):
            x,y=meta.positions(v.character)[v.socket]
            distance=abs(x)+abs(y)
            return (v.kind!='release',v.character,distance if v.kind=='release' else -distance,v.socket)
        c=min(candidates,key=order)
        progress(applied,total,c)
        if cancelled():
            return BatchResult(data,applied,total,'Cancelled between operations.')
        try:
            modify(c)
            updated=read()
            ok,collateral=verify_change(c,data,updated)
        except Exception:
            return BatchResult(data,applied,total,'Write or verification failed; outcome uncertain. Compare again.',True)
        if not ok or collateral or updated.get('masterVersion')!=data.get('masterVersion'):
            return BatchResult(updated,applied,total,'Unexpected server result or master change; stopped. Compare again.',True)
        data=updated
        pending.remove(key(c))
        applied+=1
    return BatchResult(data,applied,total,'All confirmed node changes verified.')


def reset_plan(profile, data, meta, region):
    """Plan a clean node slate only for boards in the chosen preset.

    Preserve the root and every connector. Boards with occupied non-root
    sockets are skipped rather than guessing how the server handles them.
    """
    from board_import import ResetGroup, NODE, CHAR
    _,_,boards=live_state(data)
    groups=[]
    blocked={}
    for cid in sorted(profile['characters']):
        if cid not in boards:
            blocked[cid]='No live board returned'
            continue
        nodes,cards=boards[cid]
        targets=nodes-{'S-001'}
        if not targets:
            continue
        if region.lower()=='jp':
            blocked[cid]='JP master data not verified'
        elif not data.get('masterVersion') or data['masterVersion']!=meta.data.get('masterVersion'):
            blocked[cid]='Live master version differs; refresh metadata first'
        elif not CHAR.fullmatch(cid) or any(not NODE.fullmatch(n) or n not in meta.positions(cid) or not meta.node(cid,n) for n in targets):
            blocked[cid]='Unknown node or board in current metadata'
        elif set(cards)-{'S-001'}:
            blocked[cid]='Remove equipped non-root connectors in game first: '+', '.join(sorted(set(cards)-{'S-001'}))
        else:
            groups.append(ResetGroup(cid,tuple(sorted(targets))))
    return groups,blocked


def reset_all_nodes(profile, snapshot, meta, region, uid, approved, read, modify,
                    cancelled=lambda:False, progress=lambda *_:None):
    """One explicit, complete reset list per approved member, verified before continuing."""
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
        expected=dict(boards)
        nodes,cards=boards[group.character]
        expected[group.character]=(nodes-set(group.nodes),cards)
        try:
            modify(group)
            updated=read()
            new_uid,new_owned,new_boards=live_state(updated)
        except Exception:
            return BatchResult(data,applied,total,'Reset or verification failed; outcome uncertain. Compare again.',True)
        if (new_uid!=old_uid or new_owned!=owned or new_boards!=expected
            or updated.get('masterVersion')!=data.get('masterVersion')):
            return BatchResult(updated,applied,total,'Unexpected reset result; stopped. Compare again.',True)
        data=updated
        applied+=len(group.nodes)
    reason='All approved node resets verified. Original preset is ready to compare again.'
    if blocked:
        reason+=' '+str(len(blocked))+' board(s) skipped; resolve their listed blockers before resetting.'
    return BatchResult(data,applied,total,reason)
