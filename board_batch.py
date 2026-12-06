"""Apply a confirmed set of node differences, one verified operation at a time."""
from dataclasses import dataclass
from board_import import live_state, verify_change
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
