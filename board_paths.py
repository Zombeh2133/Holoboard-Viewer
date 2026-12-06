"""Inferred skill-tree paths for diagnostics and explicitly approved bridge nodes.

Geometry is NOT the game's authoritative dependency graph. This module never sends RPCs.
"""
from copy import deepcopy
from heapq import heappop, heappush
from board_import import desired_nodes, live_state


def _graph(positions, valid=None):
    """Cardinal neighbours only; do not assume diagonal edges are legal."""
    if valid is None:
        valid=set(positions)
    valid=set(valid)&set(positions)
    coord={tuple(positions[n]):n for n in valid}
    if len(coord)!=len(valid):
        return {}
    result={}
    for node in sorted(valid):
        x,y=positions[node]
        result[node]=tuple(sorted(
            coord[p] for p in ((x+1,y),(x-1,y),(x,y+1),(x,y-1))
            if p in coord
        ))
    return result


def _route(graph, zero_cost, destination):
    """Find a route minimizing additional unlocks, then number of hops."""
    if 'S-001' not in graph or destination not in graph:
        return ()
    zero_cost=set(zero_cost)|{'S-001'}
    distance={'S-001':(0,0)}
    previous={}
    queue=[(0,0,'S-001')]
    while queue:
        extras,hops,node=heappop(queue)
        if (extras,hops)!=distance[node]:
            continue
        if node==destination:
            result=[node]
            while result[-1]!='S-001':
                result.append(previous[result[-1]])
            return tuple(reversed(result))
        for nxt in graph[node]:
            candidate=(extras+(nxt not in zero_cost),hops+1)
            if candidate<distance.get(nxt,(float('inf'),float('inf'))):
                distance[nxt]=candidate
                previous[nxt]=node
                heappush(queue,(*candidate,nxt))
    return ()


def suggest_bridges(profile, data, meta):
    """Return a separate preset and inferred intermediate nodes to ask permission for.

    The caller must explicitly confirm *all* extra node targets before any writes.
    Nodes already unlocked but omitted from the original JSON can be retained as
    path nodes; no existing JSON profile object is modified.
    """
    augmented=deepcopy(profile)
    _,_,boards=live_state(data)
    additions={}
    unresolved={}
    for cid,board in augmented['characters'].items():
        if cid not in boards:
            unresolved[cid]='No live board returned'
            continue
        positions=meta.positions(cid)
        selected=desired_nodes(board)
        valid={n for n in positions if meta.node(cid,n)}
        graph=_graph(positions,valid)
        if 'S-001' not in graph or any(n not in graph for n in selected):
            unresolved[cid]='Incomplete or ambiguous grid / master data'
            continue
        released,cards=boards[cid]
        active=set(released)|set(cards)
        result=set(selected)
        def distance(node):
            sx,sy=positions['S-001'];x,y=positions[node]
            return abs(x-sx)+abs(y-sy),node
        for target in sorted(selected,key=distance):
            # Prefer paths through selected or currently unlocked nodes; any
            # extra nodes on a chosen path become explicit session targets.
            path=_route(graph,result|active,target)
            if not path:
                unresolved[cid]='No inferred route to '+target
                break
            result.update(path)
        if cid in unresolved:
            continue
        extras=tuple(sorted(result-selected-{'S-001'},key=distance))
        if extras:
            board['selectedNodeIds']=sorted(result-{'S-001'})
            additions[cid]=extras
    return augmented,additions,unresolved


def required_locked_socket(data,meta,cid,nid):
    """Find a connector socket every inferred root-to-node path crosses.

    This is a conservative safety guard, not a proof of the game's exact
    routing. It is intentionally applied even when 'let game validate'
    is enabled, so a remote disconnected branch is not sent blindly.
    """
    _,_,boards=live_state(data)
    if cid not in boards:
        return None
    pos=meta.positions(cid)
    graph=_graph(pos,{n for n in pos if meta.node(cid,n)})
    if nid not in graph or 'S-001' not in graph:
        return None
    released,cards=boards[cid]
    active=set(released)|set(cards)|{'S-001'}
    # If already adjacent/reachable without buying intermediate nodes,
    # connector gating is unnecessary.
    from board_checks import reachable
    if nid in reachable(pos,active|{nid}):
        return None
    for socket in ('S-002','S-003','S-004'):
        if socket not in graph or socket in active or nid==socket:
            continue
        # The connector is mandatory only if the entire master-data graph
        # loses access to this node without the socket. Avoid guessing if
        # some alternative route exists.
        without={n:tuple(x for x in edges if x!=socket)
                 for n,edges in graph.items() if n!=socket}
        if not _route(without,active,nid):
            return socket
    return None


def suggest_required_socket_unlocks(profile,data,meta):
    """Report mandatory sockets without authorizing unknown connector writes.

    A direct ReleaseNode for an empty S-004 returned gRPC INVALID_ARGUMENT.
    The client cannot currently reproduce the game's in-UI socket activation.
    Return the original session profile unchanged and list sockets for manual
    in-game activation; never silently add them as ReleaseNode targets.
    """
    augmented=deepcopy(profile)
    _,_,boards=live_state(data)
    additions={}
    for cid,board in augmented['characters'].items():
        if cid not in boards:
            continue
        selected=desired_nodes(board)
        released,cards=boards[cid]
        active=released|set(cards)|{'S-001'}
        required=set()
        preserve=set()
        # A manually activated empty socket is absent from the source JSON,
        # but must be retained for all desired nodes beyond it. Otherwise
        # Apply All would incorrectly propose resetting it after unlocking
        # the outer branch.
        pos=meta.positions(cid)
        graph=_graph(pos,{n for n in pos if meta.node(cid,n)})
        for target in sorted(selected):
            if target not in graph or target.startswith('S-'):
                continue
            for socket in ('S-002','S-003','S-004'):
                if socket not in graph or socket in selected:
                    continue
                without={n:tuple(v for v in neighbours if v!=socket)
                         for n,neighbours in graph.items() if n!=socket}
                if _route(without,active,target):
                    continue
                if socket in active:
                    preserve.add(socket)
                else:
                    required.add(socket)
        if preserve:
            board['selectedNodeIds']=sorted(set(board['selectedNodeIds'])|preserve)
        if required:
            additions[cid]=tuple(sorted(required))
    return augmented,additions


def describe_path_gap(profile,data,meta,cid,nid):
    """Explain local grid inference without claiming game prerequisites."""
    _,_,boards=live_state(data)
    if cid not in boards or cid not in profile['characters']:
        return 'No live board or preset for member'
    selected=desired_nodes(profile['characters'][cid])
    released,cards=boards[cid]
    active=set(released)|set(cards)
    positions=meta.positions(cid)
    graph=_graph(positions,{n for n in positions if meta.node(cid,n)})
    path=_route(graph,selected|active,nid)
    if not path:
        return 'No inferred route from root; game validation or metadata review needed'
    missing=[n for n in path if n not in selected and n!='S-001']
    if missing:
        detail=', '.join(missing[:4])
        if len(missing)>4:detail+=f' (+{len(missing)-4} more)'
        return 'Possible path nodes missing from preset: '+detail+' (grid inference)'
    waiting=[n for n in path if n in selected and n not in active and n!=nid]
    if waiting:
        return 'Waiting for other selected nodes: '+', '.join(waiting[:4])+' (grid inference)'
    return 'Inferred path differs from game; try optional game validation'


def blocked_report(profile,data,meta,changes):
    """Structured human-readable report for the skipped node rows."""
    lines=[]
    missing=waiting=other=0
    for change in changes:
        if change.ready:
            continue
        reason=change.issue or 'Unavailable'
        if change.kind=='release' and reason.startswith('Unlock requires connector socket '):
            socket=reason.split('socket ',1)[1].split(' ',1)[0]
            selected=desired_nodes(profile['characters'][change.character])
            if socket not in selected:
                reason=(f'Missing required connector socket {socket} from JSON; '
                        'unlock it manually in game, then Compare with game')
                missing+=1
            else:
                reason=f'Waiting for connector socket {socket} to unlock first'
                waiting+=1
        elif change.kind=='release' and reason=='Unlock requires a connected neighboring node':
            reason=describe_path_gap(profile,data,meta,change.character,change.socket)
            if reason.startswith('Possible path nodes'):
                missing+=1
            else:
                waiting+=1
        else:
            other+=1
        lines.append(f'{meta.name(change.character)} ({change.character}) / {change.socket}: {reason}')
    return lines,{'missing_path':missing,'waiting_or_uncertain':waiting,'other':other}
