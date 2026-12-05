"""Refresh from public EN master data or an explicitly configured local checkout."""
import json, os, re, tempfile, sys
from pathlib import Path
from urllib.request import urlopen
from collections import defaultdict

TABLES=('Character','SkillTreeNodePosition','SkillTreeNode','SkillTreeEffect',
        'LangGeneratedSkillTreeEffect_Eng','Card','LangCard_Eng','Condition',
        'Item','LangItem_Eng','PlayerLevel')
BASE='https://raw.githubusercontent.com/HolodoriDB/holodori-db-eng-diff/main/'
ROOT=Path(__file__).resolve().parent
CACHE_ROOT=(Path(os.environ.get('LOCALAPPDATA') or Path.home())/'HoloboardViewer' if getattr(sys,'frozen',False) else ROOT)
CACHE=CACHE_ROOT/'master_cache'/'board_metadata.json'

def build(tables,version):
    data={'source':version,'masterVersion':version,'characters':{},'positions':{},
          'nodes':{},'effects':{},'cards':{},'items':{},'levels':[],
          'conditions':{},'pointIds':{}}
    def lang(table):return {x['id']:x['text'] for x in tables[table]}
    effects=lang('LangGeneratedSkillTreeEffect_Eng'); cards=lang('LangCard_Eng'); items=lang('LangItem_Eng')
    for x in tables['Character']:
        data['characters'][x['id']]=[x.get('nameEng') or x['id'],x.get('skillTreeNodePositionGroupId','')]
        data['pointIds'][x['id']]=x.get('skillTreePointId','')
    for x in tables['SkillTreeNodePosition']:
        data['positions'].setdefault(x['groupId'],{})[x['skillTreeNodeGroupId']]=[x.get('positionX',0),x.get('positionY',0)]
    groups=set()
    for x in tables['SkillTreeNode']:
        req=list(dict.fromkeys(v for v in (x.get('unlockConditionGroupId'),x.get('viewConditionGroupId')) if v))
        groups.update(req)
        data['nodes'].setdefault(x['groupId'],[]).append([x.get('characterIds',[]),x.get('grade',1),
            x.get('skillTreeEffectId',''),x.get('consumptionSkillTreePointQuantity',0),
            [[r['resourceId'],r['quantity']] for r in x.get('consumptions',[])],
            req[0] if req else '',req])
    for x in tables['SkillTreeEffect']:
        data['effects'][x['id']]=[effects.get(x['descriptionLangId'],'Effect unavailable'),x.get('value','0'),x.get('skillTreeEffectTargetId','')]
    for x in tables['Card']:
        data['cards'][x['id']]=[x['characterId'],cards.get(x['nameLangId'],x['id']),bool(x.get('skillTreeConnectEffectId'))]
    for x in tables['Item']:data['items'][x['id']]=items.get(x['nameLangId'],x['id'])
    data['levels']=sorted([x['level'],int(x.get('exp',0))] for x in tables['PlayerLevel'])
    for x in tables['Condition']:
        if x['groupId'] in groups:data['conditions'].setdefault(x['groupId'],[]).append(x)
    return data

def validate(data,baseline):
    for key in ('characters','positions','nodes','effects','cards','items','conditions','pointIds','levels'):
        if not data.get(key):raise ValueError('Missing metadata table: '+key)
    for key in ('characters','positions','nodes','effects','cards'):
        if not set(baseline[key]) <= set(data[key]):raise ValueError('Source is older or incomplete: '+key)
    for model,pos in data['positions'].items():
        if 'S-001' not in pos or len(set(map(tuple,pos.values())))!=len(pos):raise ValueError('Invalid board layout: '+model)
    return data

def load_cached(bundled):
    try:return validate(json.loads(CACHE.read_text(encoding='utf-8')),bundled)
    except (OSError,ValueError,TypeError,KeyError):return bundled

def refresh(current,expected_version=None):
    local=os.getenv('HOLOBOARD_MASTER_DIR')
    def read(name):
        if local:return (Path(local)/name).read_text(encoding='utf-8')
        with urlopen(BASE+name,timeout=12) as response:
            data=response.read(12*1024*1024+1)
            if len(data)>12*1024*1024:raise ValueError('Metadata table too large')
            return data.decode('utf-8')
    version=read('version.txt').strip()
    if not re.fullmatch('[a-fA-F0-9]{64}',version):raise ValueError('Unrecognized master version')
    if expected_version and version!=expected_version:raise ValueError('Source version differs from live game')
    if version==current.get('masterVersion'):return current,'Metadata already current'
    tables={key:[row['data'] for row in json.loads(read(key+'.json'))] for key in TABLES}
    if read('version.txt').strip()!=version:raise ValueError('Master updated during download; retry')
    data=validate(build(tables,version),current)
    CACHE.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(dir=CACHE.parent,suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as out:json.dump(data,out,ensure_ascii=False)
        os.replace(name,CACHE)
    finally:
        if os.path.exists(name):os.unlink(name)
    return data,'Metadata refreshed: '+version[:12]
