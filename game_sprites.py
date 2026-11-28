"""Read the game's local, installed Unity Addressables; never change game files.

Game sprite names confirmed by public Holobuilder UI asset inventory and
Holodori Planner board renderer. Only the local cache is written.
"""
from pathlib import Path
import json
import os
import re
import tempfile

COLORS={'R':'red','B':'blue','G':'green','Y':'yellow'}
SHELLS={f'ui_710_ico_node_{color}_{state}lv{grade}'
        for color in COLORS.values() for state in ('','deactive_') for grade in (1,2)}
REQUIRED=SHELLS|{'ui_710_ico_socket','ui_710_ico_socket_lock','ui_710_ico_socket_shadow',
                 'ui_710_ico_node_shadow','ui_710_img_star','ui_710_img_kira',
                 'ui_700_pattern_graph','ui_710_ico_grade_3_base_outline',
                 'ui_999_ico_plus','ui_999_ico_lock','ui_999_ico_potential'}
SHARED={'ui_999_pattern_wave_2_wh','ui_999_thm_base_wh_9s',
        'ui_999_thm_action_line','ui_999_inwht_b35_a55_9s','ui_999_inwht_b35_a35_9s',
        'ui_999_shadow_b8_a35_r92_9s','ui_999_outline_w6_r56_9s',
        'ui_999_shadow_b8_a35_r56_9s','ui_999_shadow_b8_a15_r56_9s',
        'ui_999_ico_arrow_change_outline','ui_999_ico_arrow_change_base',
        'ui_999_base_r96_9s','ui_999_base_r80_9s','ui_999_outline_w6_r80_9s','ui_999_outline_w6_r104_9s'}
SAFE=re.compile(r'^[a-zA-Z0-9_-]+$')
def sprite_wanted(name):
    name=name.casefold()
    if not SAFE.fullmatch(name):return False
    return (name in REQUIRED or name in SHARED or name=='connect_vector'
            or name.startswith(('ui_710_','ui_700_','img_skill_icon_tree_','img_skill_icon_active_'))
            or (name.startswith(('img_chr_','ui_999_','ui_710_','ui_700_')) and any(x in name for x in ('bg','background','pattern','wave','logo','nameplate')))
            or ('board' in name or 'skilltree' in name or 'skill_tree' in name or 'skill-tree' in name)
            and ('bg' in name or 'background' in name or 'pattern' in name))

def _read(path,default):
    try:return json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):return default

def _save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as out:
        json.dump(data,out,ensure_ascii=False);temp=Path(out.name)
    try:temp.replace(path)
    finally:temp.unlink(missing_ok=True)

def aa_dir(root):
    root=Path(root)
    choices=(root/'hololive-Dreams_Data'/'StreamingAssets'/'aa'/'StandaloneWindows64',
             root/'hololive-Dreams_Data'/'StreamingAssets'/'aa',
             root/'StandaloneWindows64',root)
    for path in choices:
        try:
            if path.is_dir() and any(path.glob('*.bundle')):return path
        except OSError:continue
    return None

def steam_roots():
    roots=[]
    if os.name=='nt':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam') as key:
                roots.append(Path(winreg.QueryValueEx(key,'SteamPath')[0]))
        except OSError:pass
        for key in ('ProgramFiles(x86)','ProgramFiles'):
            if os.environ.get(key):roots.append(Path(os.environ[key])/'Steam')
    else:
        roots += [Path.home()/'.steam'/'steam',Path.home()/'.local'/'share'/'Steam']
    return list(dict.fromkeys(roots))

def library_paths(roots):
    paths=list(roots)
    for root in roots:
        try:body=(root/'steamapps'/'libraryfolders.vdf').read_text(encoding='utf-8',errors='replace')
        except OSError:continue
        for value in re.findall(r'"path"\s+"([^"]+)"',body):
            paths.append(Path(value.replace('\\\\','\\')))
    return list(dict.fromkeys(paths))

def find_game(cache,roots=None):
    config=_read(cache/'game_install.json',{})
    explicit=os.environ.get('HOLODREAMS_DIR')
    options=[]
    if explicit:options.append(Path(explicit))
    if isinstance(config,dict) and config.get('root'):options.append(Path(config['root']))
    for lib in library_paths(steam_roots() if roots is None else roots):
        try:
            manifest=(lib/'steamapps'/'appmanifest_4282500.acf').read_text(encoding='utf-8',errors='replace')
            match=re.search(r'"installdir"\s+"([^"]+)"',manifest)
            if match:options.append(lib/'steamapps'/'common'/match.group(1))
        except OSError:pass
        options.append(lib/'steamapps'/'common'/'hololiveDreams')
    for candidate in options:
        result=aa_dir(candidate)
        if result:return result
    return None

def set_game_folder(cache,folder):
    result=aa_dir(folder)
    if not result:raise ValueError('Select the hololive Dreams game folder or its Addressables bundle folder.')
    _save(cache/'game_install.json',{'root':str(Path(folder).resolve())})
    return result

def cached_rows(cache):
    root=cache/'game_sprites'
    return [('Steam UI / '+p.stem,p) for p in sorted(root.glob('*.png')) if p.is_file()]

def extract_local(cache,*,stop=None,progress=lambda *args:None,on_sprite=lambda *args:None):
    """Scan local bundle object names, crop matching sprites, and resume across runs."""
    aa=find_game(cache)
    if aa is None:return {'found':False,'count':len(cached_rows(cache)),'missing':sorted(REQUIRED-{p.stem for _,p in cached_rows(cache)})}
    import UnityPy
    UnityPy.config.FALLBACK_UNITY_VERSION='6000.3.15f1'
    root=cache/'game_sprites';root.mkdir(parents=True,exist_ok=True)
    manifest_path=root/'scanned.json';manifest=_read(manifest_path,{})
    if not isinstance(manifest,dict) or manifest.get('version')!=3 or manifest.get('folder')!=str(aa.resolve()):
        manifest={'version':3,'folder':str(aa.resolve()),'files':{}}
    scanned=manifest.get('files',{})
    if not isinstance(scanned,dict):scanned={}
    bundles=sorted(aa.glob('*.bundle'))
    for i,bundle in enumerate(bundles,1):
        if stop and stop.is_set():break
        try:
            stat=bundle.stat();stamp=f'{stat.st_size}:{stat.st_mtime_ns}'
            previous=scanned.get(bundle.name,{})
            if previous.get('stamp')==stamp and all((root/(n+'.png')).is_file() for n in previous.get('names',[])):continue
            progress(i,len(bundles),bundle.name)
            env=UnityPy.load(str(bundle));hits=[];errors=False
            for obj in env.objects:
                if obj.type.name not in ('Sprite','Texture2D'):continue
                try:
                    name=obj.peek_name()
                    if isinstance(name,str) and sprite_wanted(name):hits.append((obj.type.name!='Sprite',name,obj))
                except Exception:continue
            seen=set()
            for is_texture,name,obj in sorted(hits,key=lambda x:(x[0],x[1])):
                if stop and stop.is_set():break
                key=name.casefold()
                if key in seen:continue
                try:
                    im=obj.read().image.convert('RGBA')
                    im.thumbnail((2048,2048))
                    path=root/(key+'.png');tmp=path.with_suffix('.tmp')
                    im.save(tmp,format='PNG');tmp.replace(path)
                    seen.add(key);on_sprite(key,path)
                except Exception:errors=True
            if not errors and not (stop and stop.is_set()):
                scanned[bundle.name]={'stamp':stamp,'names':sorted(seen)}
                manifest['files']=scanned;_save(manifest_path,manifest)
        except Exception:continue
    names={p.stem for _,p in cached_rows(cache)}
    return {'found':True,'count':len(names),'missing':sorted(REQUIRED-names)}
