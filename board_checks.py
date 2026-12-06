"""Conservative local preflight; geometry is an approximation, not server rules."""
from dataclasses import replace
from collections import Counter
import time

def decode_balances(raw, proto, schema):
    """Decode fields omitted by the pinned profile exporter using the current schema."""
    result = {}
    for field, message, id_field, output in (
        ('user_item_list','UserItem','item_id','materials'),
        ('user_skill_tree_point_list','UserSkillTreePoint','skill_tree_point_id','boardPoints')):
        try:
            number = schema.field('UserData',field)
            id_num = schema.field(message,id_field)
            qty_num = schema.field(message,'quantity')
            expiry_num = schema.field(message,'expired_time') if output=='materials' else None
            totals=Counter()
            for encoded in proto.get_list(raw,number):
                row=proto.decode(encoded)
                rid=proto.get_str(row,id_num)
                if not rid: raise ValueError('Missing inventory ID')
                if expiry_num:
                    expiry=proto.get_int(row,expiry_num)
                    if expiry and expiry <= int(time.time()*1000): continue
                qty=proto.get_int(row,qty_num)
                if qty<0: raise ValueError('Negative quantity')
                totals[rid]+=qty
            result[output]=dict(totals)
        except Exception:
            result[output]=None
    return result

def reachable(positions, active, start='S-001'):
    """Orthogonal grid adjacency, inferred from coordinates; no authoritative edge table."""
    active=set(active)|{'S-001'}
    lookup={tuple(positions[n]):n for n in active if n in positions}
    if start not in active or start not in positions:return set()
    seen={start}; todo=[start]
    while todo:
        n=todo.pop();x,y=positions[n]
        for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
            other=lookup.get((x+dx,y+dy))
            if other and other not in seen:
                seen.add(other);todo.append(other)
    return seen

def connector_keep_nodes(positions, released, cards):
    """Retain occupied sockets and a known path to each, not entire boards.

    Coordinates are only an inferred graph. If a socket is not reachable
    from the root, conservatively retain its existing component and sector.
    """
    from collections import deque
    active=set(released)|set(cards)|{'S-001'}
    lookup={tuple(positions[n]):n for n in active if n in positions}
    parents={'S-001':None}
    todo=deque(['S-001'] if 'S-001' in positions else [])
    while todo:
        n=todo.popleft();x,y=positions[n]
        for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
            other=lookup.get((x+dx,y+dy))
            if other is not None and other not in parents:
                parents[other]=n;todo.append(other)
    keep={'S-001'}|set(cards)
    for socket in sorted(set(cards)-{'S-001'}):
        if socket in parents:
            node=socket
            while node is not None:
                keep.add(node)
                node=parents[node]
        else:
            keep.update(reachable(positions,active,start=socket))
            if socket in positions:
                sx,sy=positions[socket]
                # Preserve the occupied socket's arm when its path is uncertain.
                for node in active:
                    if node not in positions:continue
                    x,y=positions[node]
                    if (sx and x*sx>0 and abs(x)>=abs(y)) or (sy and y*sy>0 and abs(y)>=abs(x)):
                        keep.add(node)
    return keep


def level_for(meta,data):
    exp=data.get('userProfile',{}).get('exp')
    if not isinstance(exp,int):return None
    levels=meta.data.get('levels',[])
    return max((level for level,threshold in levels if exp>=threshold),default=None)

def costs(meta,cid,nid,data):
    row=meta.node(cid,nid)
    if row is None:return []
    materials=data.get('materials')
    points=data.get('boardPoints')
    result=[]
    for rid,qty in row[4]:
        result.append((meta.data.get('items',{}).get(rid,rid),int(qty),
                       None if materials is None else materials.get(rid,0)))
    if row[3]:
        pid=meta.data.get('pointIds',{}).get(cid)
        result.append(('Board points',int(row[3]),None if points is None or not pid else points.get(pid,0)))
    return result

def preflight(change,meta,data,region,*,server_check=False):
    if change.issue:return change
    from board_import import live_state
    _,_,boards=live_state(data)
    cid,nid=change.character,change.socket
    released,cards=boards.get(cid,(set(),{}))
    pos=meta.positions(cid)
    row=meta.node(cid,nid)
    issue=''
    if region=='jp':
        issue='JP rules not verified against Global master data'
    elif data.get('masterVersion') and meta.data.get('masterVersion')!=data['masterVersion']:
        issue='Live master version differs; refresh metadata first'
    elif not row or nid not in pos:
        issue='Node not found in current metadata'
    elif change.kind=='connect':
        card=meta.data.get('cards',{}).get(change.after)
        if not card or len(card)<3 or not card[2]:issue='Card connector eligibility unavailable or not a connector card'
    else:
        active=set(released)|set(cards)|{'S-001'}
        if not active <= set(pos):
            issue='Live board has unknown coordinates'
        elif change.kind=='reset':
            remaining=active-{nid}
            if nid in cards:
                return replace(change,issue='Skipped: occupied connector socket')
            for socket in set(cards)-{'S-001'}:
                before=reachable(pos,active,start=socket)
                after=reachable(pos,remaining,start=socket)
                if ('S-001' in before and 'S-001' not in after) or (
                    'S-001' not in before and nid in connector_keep_nodes(pos,released,cards)):
                    return replace(change,issue='Skipped: protects an equipped connector path')
            # Unrelated pre-existing disconnected components must not block a leaf reset.
            component=reachable(pos,active,start=nid)-{nid}
            root_before=reachable(pos,active)-{nid}
            root_after=reachable(pos,remaining)
            split=bool(component and not component <= reachable(pos,remaining,start=min(component)))
            if not server_check and (not root_before <= root_after or split):
                issue='Reset may disconnect dependent nodes'
        elif change.kind=='release':
            if not server_check and nid not in reachable(pos,active|{nid}):
                issue='Unlock requires a connected neighboring node'
            else:
                level=level_for(meta,data)
                groups=row[6] if len(row)>6 else ([row[5]] if row[5] else [])
                for group in groups:
                    conditions=meta.data.get('conditions',{}).get(group,[])
                    if not conditions:
                        issue='Unknown node requirement: '+group;break
                    for condition in conditions:
                        if condition.get('type')!='CONDITION_TYPE_PLAYER_LEVEL' or condition.get('minMaxType')!='CONDITION_MIN_MAX_TYPE_MIN':
                            issue='Unsupported node requirement';break
                        if level is None or level<int(condition['min']):
                            issue='Requires player level '+str(condition['min']);break
                    if issue:break
                if not issue:
                    for name,needed,available in costs(meta,cid,nid,data):
                        if available is None:
                            issue='Balance unavailable: '+name;break
                        if available<needed:
                            issue=f'Insufficient {name}: {available}/{needed}';break
    return replace(change,issue=issue) if issue else change

def checked_plan(profile,data,meta,region,*,server_check=False):
    from board_import import plan
    changes,add,remove=plan(profile,data)
    return [preflight(c,meta,data,region,server_check=server_check) for c in changes],add,remove
