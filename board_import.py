"""Hoshidori v1 parsing and single-operation change planning."""
import json,re
from pathlib import Path
from dataclasses import dataclass

CHAR=re.compile(r'chr-\d{5}')
NODE=re.compile(r'[RB GYS]-\d{3}'.replace(' ',''))
CARD=re.compile(r'card-\d{5}-\d-[a-z0-9]+-\d{4}-\d{2}')
SOCKETS={'S-001','S-002','S-003','S-004'}
# Hoshidori summer preview aliases, matched to live export and public Card/Character master rows.
CARD_ALIASES={
    'card-upcoming-summer-koyori':'card-00037-5-uniq-0086-00',
    'card-upcoming-summer-polka':'card-00034-5-uniq-0090-00',
    'card-upcoming-summer-kobo':'card-03009-5-uniq-0088-00',
    'card-upcoming-summer-baelz':'card-04012-5-uniq-0087-00',
}

def unique_object(items):
    result={}
    for k,v in items:
        if k in result:raise ValueError('Duplicate JSON key: '+k)
        result[k]=v
    return result

def load_profiles(path):
    path=Path(path)
    if path.stat().st_size>5*1024*1024:raise ValueError('JSON exceeds 5 MiB')
    doc=json.loads(path.read_text(encoding='utf-8-sig'),object_pairs_hook=unique_object)
    if not isinstance(doc,dict) or doc.get('format')!='holodori-node-profiles' or type(doc.get('version')) is not int or doc['version']!=1:
        raise ValueError('Expected holodori-node-profiles version 1')
    profiles=doc.get('profiles')
    if not isinstance(profiles,list) or not profiles:raise ValueError('No profiles')
    for profile in profiles:
        if not isinstance(profile,dict) or not isinstance(profile.get('name'),str) or not isinstance(profile.get('characters'),dict):raise ValueError('Invalid profile')
        for cid,b in profile['characters'].items():
            if not CHAR.fullmatch(cid) or not isinstance(b,dict):raise ValueError('Invalid character: '+cid)
            nodes=b.get('selectedNodeIds');cards=b.get('connectCards',{})
            if not isinstance(nodes,list) or any(not isinstance(n,str) or not NODE.fullmatch(n) for n in nodes) or len(set(nodes))!=len(nodes):raise ValueError('Invalid nodes: '+cid)
            if not isinstance(cards,dict) or any(s not in SOCKETS or not isinstance(c,str) or not c or len(c)>128 for s,c in cards.items()):raise ValueError('Invalid connector map: '+cid)
    return profiles

@dataclass(frozen=True)
class Change:
    character:str
    socket:str
    before:str
    after:str
    issue:str=''
    kind:str='release'
    @property
    def ready(self):return not self.issue and self.before!=self.after

def live_state(data):
    uid=data.get('user',{}).get('publicUserId')
    if not uid:raise ValueError('No live account ID')
    owned={x['cardId'] for x in data['userCardList'] if x.get('cardId')}
    boards={}
    for b in data['userCharacterSkillTreeList']:
        cid=b['characterId'];s=b['connectedSkillTreeNodeGroupIds'];c=b['connectedSkillTreeNodeCardIds']
        if len(s)!=len(c) or len(set(s))!=len(s) or cid in boards:raise ValueError('Ambiguous live board data: '+cid)
        boards[cid]=(set(b['releasedSkillTreeNodeGroupIds']),{n:v for n,v in zip(s,c) if v})
    return uid,owned,boards

def desired_nodes(board):
    """Node-only targets, including the unlocked sockets requested by the JSON.

    The connectCards map authorizes unlocking its socket but NEVER placing
    the mapped card. The central S-001 socket is immutable.
    """
    sockets=set(board.get('connectCards', {})) & (SOCKETS-{'S-001'})
    return (set(board['selectedNodeIds']) | sockets) - {'S-001'}

def plan(profile,data):
    uid,owned,boards=live_state(data)
    desired=profile['characters'];changes=[];node_add=node_remove=0
    for cid,b in desired.items():
        live=boards.get(cid);released,current=live if live is not None else (set(),{})
        target=desired_nodes(b)
        # An equipped socket is already active even when the exporter omits
        # its ID from releasedSkillTreeNodeGroupIds.
        existing=(released | set(current)) - {'S-001'}
        additions=target-existing
        # ResetNode detaches an equipped card as well as resetting its socket,
        # even if the socket was not separately listed as released.
        removals=existing-target
        node_add+=len(additions);node_remove+=len(removals)
        for n in sorted(additions):
            changes.append(Change(cid,n,'Locked','Unlocked','No live board for character' if live is None else '',kind='release'))
        for n in sorted(removals):
            changes.append(Change(cid,n,'Unlocked','Locked',kind='reset'))
    return changes,node_add,node_remove

def confirm_single(profile,fresh,expected_uid,change):
    if live_state(fresh)[0]!=expected_uid:raise ValueError('Live account changed; validate again')
    changes,_,_=plan(profile,fresh)
    if not change.ready or change not in changes:raise ValueError('Selected change no longer matches live state; validate again')
    return change

RPC_METHODS={'release':'rpc.api.SkillTree/ReleaseNode','reset':'rpc.api.SkillTree/ResetNode'}

@dataclass(frozen=True)
class ResetGroup:
    character: str
    nodes: tuple


# ReleaseNode and ResetNode each accept repeated node_group_ids on the wire.
# Limit Apply All batches; Reset All's existing per-member operation is separate.
MAX_NODE_BATCH=20


@dataclass(frozen=True)
class NodeBatch:
    character: str
    kind: str
    nodes: tuple


def rpc_request(change,proto):
    if isinstance(change,NodeBatch):
        if (change.kind not in ('release','reset') or
            not CHAR.fullmatch(change.character) or
            not 1<=len(change.nodes)<=MAX_NODE_BATCH or
            len(change.nodes)!=len(set(change.nodes)) or
            any(not isinstance(n,str) or not NODE.fullmatch(n) or n=='S-001' for n in change.nodes)):
            raise ValueError('Invalid node batch')
        return RPC_METHODS[change.kind],proto.message(
            proto.string_field(1,change.character),
            *(proto.string_field(2,n) for n in change.nodes))

    if isinstance(change,ResetGroup):
        if (not CHAR.fullmatch(change.character) or not change.nodes
            or len(set(change.nodes))!=len(change.nodes)
            or any(not NODE.fullmatch(n) or n=='S-001' for n in change.nodes)):
            raise ValueError('Invalid bulk reset')
        return RPC_METHODS['reset'],proto.message(
            proto.string_field(1,change.character),
            *(proto.string_field(2,n) for n in change.nodes))

    if not change.ready or change.kind not in RPC_METHODS:raise ValueError('Operation not eligible')
    if not CHAR.fullmatch(change.character) or not NODE.fullmatch(change.socket):raise ValueError('Invalid node or character')
    if change.socket=='S-001':raise ValueError('Root socket cannot be modified as a node')
    return RPC_METHODS[change.kind],proto.message(proto.string_field(1,change.character),proto.string_field(2,change.socket))

def verify_batch(batch,before,after):
    """Require the exact batch effects and no changes on other boards.

    Material and board-point deductions are expected game-side side effects,
    but owned cards and all untargeted boards/connectors must be unchanged.
    """
    if not isinstance(batch,NodeBatch):
        raise ValueError('Expected node batch')
    uid,owned,old=live_state(before)
    new_uid,new_owned,new=live_state(after)
    if batch.character not in old or batch.character not in new:
        return False,[batch.character]
    nodes,cards=old[batch.character]
    expected_nodes=set(nodes)
    expected_cards=dict(cards)
    if batch.kind=='release':
        expected_nodes.update(batch.nodes)
    elif batch.kind=='reset':
        expected_nodes.difference_update(batch.nodes)
        for socket in batch.nodes:
            expected_cards.pop(socket,None)
    else:
        raise ValueError('Unknown batch kind')
    expected=dict(old)
    expected[batch.character]=(expected_nodes,expected_cards)
    collateral=[cid for cid in sorted(set(old)|set(new))
                if expected.get(cid)!=new.get(cid)]
    return new_uid==uid and new_owned==owned and not collateral,collateral


def verify_change(change,before,after):
    uid,_,old=live_state(before);new_uid,_,new=live_state(after)
    if uid!=new_uid:raise ValueError('Account changed during verification')
    if change.character not in new:raise ValueError('Board missing during verification')
    released,cards=new[change.character]
    if change.kind=='release':ok=change.socket in released
    elif change.kind=='reset':ok=change.socket not in released and change.socket not in cards
    else:raise ValueError('Unknown operation')
    expected_nodes,expected_cards=old[change.character]
    expected_nodes=set(expected_nodes);expected_cards=dict(expected_cards)
    if change.kind=='release':
        expected_nodes.add(change.socket)
    elif change.kind=='reset':
        expected_nodes.discard(change.socket)
        # Require the paired card to be detached. Unrelated socket cards
        # must remain unchanged, and the root is never a reset target.
        expected_cards.pop(change.socket,None)
    collateral=[]
    for cid in sorted(set(old)|set(new)):
        expected=(expected_nodes,expected_cards) if cid==change.character else old.get(cid)
        if new.get(cid)!=expected:collateral.append(cid)
    return ok,collateral
