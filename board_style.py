"""Resolve locally extracted art conservatively; use readable fallback icons."""
import re
from pathlib import Path
from PIL import Image,ImageDraw,ImageOps
import hashlib
from game_sprites import COLORS

def normalize(s):
    return re.sub(r'[^a-z0-9]+','_',str(s).casefold()).strip('_')

def effect_key(effect):
    return normalize(str(effect.get('effectType','')).split('SKILL_TREE_EFFECT_TYPE_')[-1]+str(effect.get('iconAssetIdSuffix','')))

def effect_asset(effect):
    core=str(effect.get('effectType','')).split('SKILL_TREE_EFFECT_TYPE_')[-1].lower().replace('_','')
    suffix=str(effect.get('iconAssetIdSuffix') or '')
    return 'img_skill_icon_tree_'+core+suffix if core else None

def active_skill_asset(effect):
    skill=str(effect.get('liveActiveSkillId') or '')
    return 'img_skill_icon_active_'+skill.rsplit('-',1)[-1].replace('_','').lower() if skill else None

def effect_art(rows,effect):
    """Tree art plus an inner active-skill glyph for level-up frames."""
    name=effect_asset(effect);active=active_skill_asset(effect)
    frame=find_exact(rows,name)
    inner=find_exact(rows,active)
    if name=='img_skill_icon_tree_livedeckleaderactiveskilladdition' and inner:
        return inner,None,active
    if name=='img_skill_icon_tree_livedeckleaderactiveskilllevelup' and inner:
        return (frame,inner,name) if frame else (inner,None,active)
    return (frame,None,name) if frame else (None,None,name)

def object_name(name):
    # The cache names are "bundle / 000_sprite_name" or "Steam UI / sprite_name".
    leaf=str(name).rsplit(' / ',1)[-1]
    return re.sub(r'^\d{3}_','',Path(leaf).stem).casefold()

def find_exact(rows,name):
    if not name:return None
    target=name.casefold()
    found=[]
    for title,path in rows:
        obj=object_name(title)
        if obj==target or (obj=='image' and str(title).split(' / ',1)[0].casefold()==target):
            found.append((not str(title).startswith('Steam UI / '),str(path),path))
    # Prefer the original cropped local sprite if available.
    dedicated=[(str(path),path) for title,path in rows if str(title).startswith('Exact CDN / ') and object_name(title)==target]
    if dedicated:return min(dedicated)[1]
    return min(found)[2] if found else None

BRANCH_GRADIENT={
    'R':('#ff983d','#ff386e'),'B':('#3dcbff','#3866ff'),
    'G':('#7ef9b7','#00cd7b'),'Y':('#ff9e2d','#ffc941')
}
def node_face(branch,unlocked,size):
    """Colored center underneath the symbol; unlocked nodes are not transparent."""
    size=max(1,int(size))
    colors=BRANCH_GRADIENT.get(branch,('#b9bed0','#62628e'))
    if not unlocked:colors=('#d6dbe8','#a6b0c6')
    from PIL import ImageColor
    lo,hi=map(ImageColor.getrgb,colors)
    image=Image.new('RGBA',(size,size))
    pixels=image.load()
    for y in range(size):
        for x in range(size):
            f=(x+y)/max(1,2*(size-1))
            pixels[x,y]=tuple(round(a+(b-a)*f) for a,b in zip(lo,hi))+(255,)
    mask=Image.new('L',(size,size));ImageDraw.Draw(mask).ellipse((0,0,size-1,size-1),fill=255)
    image.putalpha(mask)
    return image

def card_square(image,size):
    """Round the corners of the square in-game thumbnail, never distort it."""
    size=max(1,int(size))
    result=ImageOps.fit(image.convert('RGBA'),(size,size),method=Image.Resampling.LANCZOS)
    mask=Image.new('L',(size,size));ImageDraw.Draw(mask).rounded_rectangle((0,0,size-1,size-1),radius=max(1,round(size*.19)),fill=255)
    from PIL import ImageChops
    result.putalpha(ImageChops.multiply(result.getchannel('A'),mask))
    return result

def duplicate_effects(rows):
    """Detect suspicious identical parameter glyphs, not legitimately shared reward icons."""
    names=['img_skill_icon_tree_'+x for x in ('allparameterup','performanceup','techniqueup','senseup')]
    hashes={}
    for name in names:
        path=find_exact(rows,name)
        if path:
            try:
                with Image.open(path) as im:
                    im=im.convert('RGBA');im.thumbnail((64,64))
                    key=hashlib.sha256(im.tobytes()).hexdigest()
                hashes.setdefault(key,[]).append(name)
            except Exception:continue
    return {name for group in hashes.values() if len(group)>1 for name in group}

def shell_asset(node_id,grade,unlocked):
    if node_id.startswith('S-'):return 'ui_710_ico_socket' if unlocked else 'ui_710_ico_socket_lock'
    color=COLORS.get(node_id[:1])
    if not color:return None
    return f'ui_710_ico_node_{color}_{"deactive_" if not unlocked else ""}lv{2 if grade>=2 else 1}'

def sprite_key(node_id,node,effect):
    if node_id.startswith('S-'):return 'socket'
    return 'node:'+node_id[:1]+':'+str(node.get('grade',1))+':'+effect_key(effect)

def find_node(rows,node_id,node,effect):
    exact=find_exact(rows,effect_asset(effect))
    if exact:return exact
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
