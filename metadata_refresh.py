"""Refresh EN master data from the preferred fork, upstream, or a local checkout."""
import json, os, re, tempfile, sys, shutil, subprocess
from pathlib import Path
from urllib.request import urlopen
from collections import defaultdict

TABLES=('Character','SkillTreeNodePosition','SkillTreeNode','SkillTreeEffect',
        'LangGeneratedSkillTreeEffect_Eng','Card','LangCard_Eng','Condition',
        'Item','LangItem_Eng','PlayerLevel')
PREFERRED_REPO='Zombeh2133/holodori-db-eng-diff'
UPSTREAM_REPO='HolodoriDB/holodori-db-eng-diff'
MAX_BYTES=12*1024*1024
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

def _read_raw(repo,name):
    with urlopen('https://raw.githubusercontent.com/'+repo+'/main/'+name,timeout=12) as response:
        data=response.read(MAX_BYTES+1)
    if len(data)>MAX_BYTES:raise ValueError('Metadata table too large')
    return data.decode('utf-8')

def _read_private(name):
    """Use the owner's existing GitHub CLI login; never handle its token."""
    gh=shutil.which('gh')
    if not gh:raise ValueError('GitHub CLI not installed')
    env=dict(os.environ,GH_PROMPT_DISABLED='1')
    try:
        result=subprocess.run(
            [gh,'api','--hostname','github.com','--method','GET',
             '-H','Accept: application/vnd.github.raw+json',
             'repos/'+PREFERRED_REPO+'/contents/'+name+'?ref=main'],
            capture_output=True,timeout=25,check=False,env=env,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (OSError,subprocess.TimeoutExpired):
        raise ValueError('GitHub CLI unavailable') from None
    if result.returncode:raise ValueError('GitHub CLI cannot read preferred repository')
    if len(result.stdout)>MAX_BYTES:raise ValueError('Metadata table too large')
    return result.stdout.decode('utf-8')

def _refresh_source(current,expected_version,read,label):
    version=read('version.txt').strip()
    if not re.fullmatch('[a-fA-F0-9]{64}',version):raise ValueError('Unrecognized master version')
    if expected_version and version!=expected_version:
        raise ValueError('Source version '+version[:12]+' differs from live '+expected_version[:12])
    if version==current.get('masterVersion'):return current,'Metadata already current ('+label+')'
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
    return data,'Metadata refreshed: '+version[:12]+' ('+label+')'

def refresh(current,expected_version=None):
    if expected_version and current.get('masterVersion')==expected_version:
        return current,'Metadata already matches live game'
    local=os.getenv('HOLOBOARD_MASTER_DIR')
    if local:
        return _refresh_source(current,expected_version,
            lambda name:(Path(local)/name).read_text(encoding='utf-8'),'local checkout')
    sources=(
        (PREFERRED_REPO,lambda name:_read_raw(PREFERRED_REPO,name)),
        (PREFERRED_REPO+' via GitHub CLI',_read_private),
        (UPSTREAM_REPO,lambda name:_read_raw(UPSTREAM_REPO,name)),
    )
    errors=[]
    for label,read in sources:
        try:
            return _refresh_source(current,expected_version,read,label)
        except (OSError,ValueError,TypeError,KeyError) as exc:
            # Do not log subprocess output, URLs with credentials, or raw data.
            reason=str(exc) if isinstance(exc,ValueError) and str(exc).startswith((
                'Source version ','GitHub CLI ','Master updated','Unrecognized master',
                'Source is older','Missing metadata','Invalid board','Metadata table')) else type(exc).__name__
            errors.append(label+': '+reason)
    raise ValueError('No matching metadata source. '+ '; '.join(errors)+
        '. For the private preferred repo, sign in once with gh auth login; '
        'public upstream must match the live version.')
