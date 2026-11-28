"""Read-only snapshot and public master metadata."""
from collections import defaultdict
from pathlib import Path
from datetime import datetime, timezone
import json, sys, re, urllib.request, tempfile
ROOT=Path(__file__).resolve().parent
CACHE=ROOT/'master_cache'
SESSION=ROOT/'session_cache'/'last_snapshot.json'
UPSTREAM=ROOT/'vendor'/'holodori-profile-export'
BASE='https://raw.githubusercontent.com/HolodoriDB/holodori-db-eng-diff/main/'
TABLES='Character Card CardPotential SkillTreeNode SkillTreeNodePosition SkillTreeConnectEffect SkillTreeConnectEffectExtent SkillTreeEffect LangCard_Eng LangGeneratedSkillTreeEffect_Eng LangGeneratedSkillTreeConnectEffect_Eng'.split()
ALLOWED={'rpc.api.Auth/Login','rpc.api.Master/Get','rpc.api.User/Get'}
COLORS={'R':'#e87580','B':'#6aa8ee','G':'#6cc6a1','Y':'#e8c66c','S':'#bca1f5'}

def load_master(progress=lambda x:None, update=True, *, offline=False):
    CACHE.mkdir(exist_ok=True); t={}; stale=[]
    for name in TABLES:
        f=CACHE/(name+'.json')
        if offline and not f.is_file():raise RuntimeError('Cached master table missing: '+name)
        if not offline and (update or not f.exists()):
            progress('Loading public master data: '+name)
            try:
                req=urllib.request.Request(BASE+f.name,headers={'User-Agent':'HoloboardViewer/0.2'})
                with urllib.request.urlopen(req,timeout=25) as r: raw=r.read(12*1024*1024+1)
                if len(raw)>12*1024*1024 or not isinstance(json.loads(raw),list): raise ValueError('Invalid master table')
                with tempfile.NamedTemporaryFile(dir=CACHE,delete=False) as stream:
                    stream.write(raw);tmp=Path(stream.name)
                try:tmp.replace(f)
                finally:tmp.unlink(missing_ok=True)
            except Exception:
                if not f.exists():raise RuntimeError('Cannot download '+name+'. Check internet access.') from None
                stale.append(name)
        t[name]=[x.get('data',x) for x in json.loads(f.read_text(encoding='utf-8'))]
    return Master(t),stale

def snapshot_data(data):
    """Persist only the fields needed to render a board; never session credentials."""
    def rows(key,fields):
        source=data.get(key,[])
        if not isinstance(source,list):raise ValueError('Invalid '+key)
        if any(not isinstance(row,dict) for row in source):raise ValueError('Invalid '+key+' row')
        return [{k:row[k] for k in fields if k in row} for row in source]
    profile=data.get('userProfile',{})
    user=data.get('user',{})
    if not isinstance(profile,dict) or not isinstance(user,dict):raise ValueError('Invalid account metadata')
    out={
        'user':{k:user[k] for k in ('publicUserId',) if k in user},
        'userProfile':{k:profile[k] for k in ('name',) if k in profile},
        'userCharacterList':rows('userCharacterList',('characterId',)),
        'userCardList':rows('userCardList',('cardId','potentialUpgradeCount')),
        'userCharacterSkillTreeList':rows('userCharacterSkillTreeList',('characterId','releasedSkillTreeNodeGroupIds','connectedSkillTreeNodeGroupIds','connectedSkillTreeNodeCardIds')),
    }
    # Keep a previous good snapshot if a live response is incomplete.
    if 'userCharacterSkillTreeList' not in data or not (out['userCharacterList'] or out['userCharacterSkillTreeList']):
        raise ValueError('Account snapshot contains no character or board data')
    for key,id_key in [('userCharacterList','characterId'),('userCardList','cardId'),('userCharacterSkillTreeList','characterId')]:
        for row in out[key]:
            if not isinstance(row.get(id_key),str) or not row[id_key]:raise ValueError('Invalid '+id_key)
            if key=='userCharacterSkillTreeList':
                for field in ('releasedSkillTreeNodeGroupIds','connectedSkillTreeNodeGroupIds','connectedSkillTreeNodeCardIds'):
                    value=row.get(field,[])
                    if not isinstance(value,list) or any(not isinstance(x,str) for x in value):raise ValueError('Invalid '+field)
    return out

def save_session(region,data,*,now=None):
    if region not in ('us','as','jp'):raise ValueError('Invalid region')
    payload={'version':1,'region':region,'saved_at':(now or datetime.now(timezone.utc)).isoformat(),'data':snapshot_data(data)}
    SESSION.parent.mkdir(parents=True,exist_ok=True)
    temp=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=SESSION.parent,delete=False) as stream:
            temp=Path(stream.name);json.dump(payload,stream,ensure_ascii=False)
        temp.replace(SESSION)
    finally:
        if temp is not None:temp.unlink(missing_ok=True)
    return payload

def load_session():
    if not SESSION.is_file():return None
    payload=json.loads(SESSION.read_text(encoding='utf-8'))
    if not isinstance(payload,dict) or payload.get('version')!=1 or payload.get('region') not in ('us','as','jp'):
        raise ValueError('Unsupported cached snapshot')
    saved_at=datetime.fromisoformat(payload['saved_at'])
    if saved_at.tzinfo is None:raise ValueError('Invalid snapshot timestamp')
    data=snapshot_data(payload['data'])
    master,_=load_master(update=False,offline=True)
    return Snapshot(data,master),payload['region'],saved_at

def clear_session():
    SESSION.unlink(missing_ok=True)

def read_live(region, progress=lambda x:None):
    if not UPSTREAM.is_dir():raise RuntimeError('Run Setup.bat before connecting.')
    sys.path.insert(0,str(UPSTREAM))
    from holodori_profile_export.client import GameClient
    from holodori_profile_export.sources.steam import read_credential
    from holodori_profile_export import profile
    class ReadOnlyClient(GameClient):
        def call(self,method,body=b'',token=None):
            if method not in ALLOWED:raise RuntimeError('Blocked non-read RPC: '+method)
            return super().call(method,body,token)
    progress('Reading local Steam login…')
    credential=read_credential()
    try:
        with ReadOnlyClient(region) as client:
            progress('Authenticating with game server…');token=client.auth_login(credential)
            if not token:raise RuntimeError('Login returned no session. Check region and Steam login.')
            progress('Reading all Holoboards with User/Get…')
            data=profile.build(client.user_get(token))['payload']['userData']
            return {k:data.get(k,[] if k.endswith('List') else {}) for k in ('user','userProfile','userCharacterList','userCardList','userCharacterSkillTreeList')}
    finally:del credential

class Master:
    def __init__(self,t):
        self.characters={r['id']:r for r in t.get('Character',[])};self.cards={r['id']:r for r in t.get('Card',[])}
        self.nodes=defaultdict(list);self.positions=defaultdict(dict);self.effects=defaultdict(dict);self.extents=defaultdict(list)
        for r in t.get('SkillTreeNode',[]):self.nodes[r['groupId']].append(r)
        for r in t.get('SkillTreeNodePosition',[]):self.positions[r['groupId']][r['skillTreeNodeGroupId']]=(int(r.get('positionX',0)),int(r.get('positionY',0)))
        for r in t.get('SkillTreeConnectEffect',[]):self.effects[r['id']][int(r.get('level',1))]=r
        for r in t.get('SkillTreeConnectEffectExtent',[]):self.extents[r['groupId']].append((int(r.get('positionX',0)),int(r.get('positionY',0))))
        self.potential=defaultdict(list)
        for r in t.get('CardPotential',[]):
            if r.get('effectType','').endswith('_SKILL_TREE_CONNECT_EFFECT_LEVEL_UP'):
                self.potential[r['groupId']].append((int(r['upgradeCount']),int(r['value'])))
        self.node_effects={r['id']:r for r in t.get('SkillTreeEffect',[])}
        self.lang={r['id']:re.sub(r'\[/?highlight\]','',str(r.get('text',''))) for k in TABLES if k.startswith('Lang') for r in t.get(k,[])}
    def name(self,c):return self.characters.get(c,{}).get('nameEng') or c
    def card_name(self,c):return self.lang.get(self.cards.get(c,{}).get('nameLangId')) or c
    def node(self,c,n):
        rows=self.nodes.get(n,[]);return next((r for r in rows if c in r.get('characterIds',[])),next((r for r in rows if not r.get('characterIds')),{}))
    def board_positions(self,c):return self.positions.get(self.characters.get(c,{}).get('skillTreeNodePositionGroupId'),{})
    def paths(self,c):
        """Geometric neighbors only; the schema has no explicit path edges."""
        pos=self.board_positions(c); reverse={v:k for k,v in pos.items()}
        return [(n,reverse[(x+dx,y+dy)]) for n,(x,y) in pos.items()
                for dx,dy in ((1,0),(0,1)) if (x+dx,y+dy) in reverse]
    def active_connector(self,c,owned):
        card=self.cards.get(c,{})
        levels=self.effects.get(card.get('skillTreeConnectEffectId'),{})
        if not levels or 'potentialUpgradeCount' not in owned:return None
        count=int(owned['potentialUpgradeCount'])
        # CardPotential stores the resulting level (2 at potential 5).
        level=max([1]+[v for threshold,v in self.potential.get(card.get('cardPotentialGroupId'),[]) if count>=threshold])
        return levels.get(level)
    def coverage(self,c,node,card,owned):
        """Return nodes at the active effect's relative master coordinates."""
        pos=self.board_positions(c);effect=self.active_connector(card,owned)
        if node not in pos or not effect:return set()
        x,y=pos[node];offsets=self.extents.get(effect.get('skillTreeConnectEffectExtentGroupId'),[])
        cells={(x+dx,y+dy) for dx,dy in offsets}
        return {n for n,coord in pos.items() if coord in cells}
    def connector(self,c):
        card=self.cards.get(c,{});levels=self.effects.get(card.get('skillTreeConnectEffectId'),{})
        texts=[(l,self.lang.get(r.get('descriptionLangId'),r.get('connectEffectType','Unknown'))) for l,r in sorted(levels.items())]
        shapes={tuple(sorted(self.extents.get(r.get('skillTreeConnectEffectExtentGroupId'),[]))) for r in levels.values()}
        return card,texts,list(next(iter(shapes))) if len(shapes)==1 else []

class Snapshot:
    def __init__(self,data,m):
        self.master=m;self.profile=data.get('userProfile',{});self.owned={r['cardId']:r for r in data.get('userCardList',[]) if r.get('cardId')}
        self.boards={r['characterId']:r for r in data.get('userCharacterSkillTreeList',[]) if r.get('characterId')}
        self.ids=sorted(set(self.boards)|{r['characterId'] for r in data.get('userCharacterList',[]) if r.get('characterId')},key=lambda c:m.name(c).casefold())
    def board(self,c):
        b=self.boards.get(c)
        if b is None:return set(),{},['No board record was returned for this Holomem.']
        released=set(b.get('releasedSkillTreeNodeGroupIds',[]));nodes=b.get('connectedSkillTreeNodeGroupIds',[]);cards=b.get('connectedSkillTreeNodeCardIds',[]);warn=[]
        if len(nodes)!=len(cards) or len(set(nodes))!=len(nodes):return released,{},['Cannot pair connector IDs: '+str(nodes)+' / '+str(cards)]
        pairs=dict(zip(nodes,cards));missing=(released|set(nodes))-set(self.master.board_positions(c))
        if missing:warn.append('Missing master coordinates: '+', '.join(sorted(missing)))
        return released,pairs,warn
    def node_sources(self,c,node,pairs=None):
        released,actual,_=self.board(c)
        if node not in released:return []
        pairs=actual if pairs is None else pairs
        out=[]
        for socket,card in pairs.items():
            owned=self.owned.get(card,{})
            effect=self.master.active_connector(card,owned)
            if effect and node in self.master.coverage(c,socket,card,owned):
                out.append((socket,card,effect))
        return out

def demo():
    cid='demo-ina';coords=[('S-001',0,0),('S-002',2,0),('R-001',0,1),('R-002',0,2),('R-003',0,3),('B-001',1,0),('B-002',3,0),('Y-001',-1,0),('Y-002',-2,0),('G-001',0,-1),('G-002',0,-2)]
    t={'Character':[{'id':cid,'nameEng':'Ina (demo fixture)','skillTreeNodePositionGroupId':'demo'}], 'SkillTreeNode':[{'groupId':n,'grade':1} for n,x,y in coords], 'SkillTreeNodePosition':[{'groupId':'demo','skillTreeNodeGroupId':n,'positionX':x,'positionY':y} for n,x,y in coords], 'Card':[{'id':'demo-card','characterId':cid,'nameLangId':'name','skillTreeConnectEffectId':'effect','cardPotentialGroupId':'demo-potential'}], 'CardPotential':[{'groupId':'demo-potential','upgradeCount':5,'value':'2','effectType':'CardPotentialEffectType_CARD_POTENTIAL_EFFECT_TYPE_SKILL_TREE_CONNECT_EFFECT_LEVEL_UP'}], 'SkillTreeConnectEffect':[{'id':'effect','level':1,'descriptionLangId':'desc','skillTreeConnectEffectExtentGroupId':'shape','effectPermilUp':'1000'},{'id':'effect','level':2,'descriptionLangId':'desc2','skillTreeConnectEffectExtentGroupId':'shape','effectPermilUp':'1500'}], 'SkillTreeConnectEffectExtent':[{'groupId':'shape','positionY':1},{'groupId':'shape','positionY':2}], 'LangCard_Eng':[{'id':'name','text':'Example connector'}], 'LangGeneratedSkillTreeConnectEffect_Eng':[{'id':'desc','text':'Example effect (not game data)'},{'id':'desc2','text':'Example stronger effect (not game data)'}]}
    d={'userProfile':{'name':'DEMO'},'userCardList':[{'cardId':'demo-card','potentialUpgradeCount':2}],'userCharacterSkillTreeList':[{'characterId':cid,'releasedSkillTreeNodeGroupIds':['S-001','S-002','R-001','R-002','B-001','Y-001','G-001'],'connectedSkillTreeNodeGroupIds':['S-001'],'connectedSkillTreeNodeCardIds':['demo-card']}]}
    return Snapshot(d,Master(t))
