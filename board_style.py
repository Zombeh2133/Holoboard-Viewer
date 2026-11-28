"""Resolve locally extracted art conservatively; use readable fallback icons."""
import re

def normalize(s):
    return re.sub(r'[^a-z0-9]+','_',str(s).casefold()).strip('_')

def effect_key(effect):
    return normalize(str(effect.get('effectType','')).split('SKILL_TREE_EFFECT_TYPE_')[-1]+str(effect.get('iconAssetIdSuffix','')))

def sprite_key(node_id,node,effect):
    if node_id.startswith('S-'):return 'socket'
    return 'node:'+node_id[:1]+':'+str(node.get('grade',1))+':'+effect_key(effect)

def find_node(rows,node_id,node,effect):
    key=effect_key(effect)
    if not key:return None
    # Match the entire effect identifier on a board icon, not a generic card.
    matches=[]
    for name,path in rows:
        n=normalize(name)
        if ('icon' not in n and 'node' not in n) or not re.search(r'(?:^|_)'+re.escape(key)+r'(?:_|$)',n):continue
        matches.append(path)
    unique=list(dict.fromkeys(matches))
    return unique[0] if len(unique)==1 else None

def find_background(rows,asset_id):
    if not asset_id:return None
    token=normalize(asset_id)
    matches=[]
    for name,path in rows:
        n=normalize(name)
        if not re.search(r'(?:^|_)(?:bg|background)(?:_|$)',n):continue
        if not re.search(r'(?:^|_)'+re.escape(token)+r'(?:_|$)',n):continue
        matches.append(path)
    unique=list(dict.fromkeys(matches))
    return unique[0] if len(unique)==1 else None

def glyph(effect,node_id):
    if node_id.startswith('S-'):return '+'
    k=effect_key(effect)
    for fragment,label in [('score','S'),('cool_time','↻'),('activation_probability','%'),('active_skill_level','★'),('active_skill','♫'),('performance','P'),('technique','T'),('sense','S'),('life','♥'),('reward','✦'),('parameter','✚')]:
        if fragment in k:return label
    return '✦'
