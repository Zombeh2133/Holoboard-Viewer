"""Local public artwork cache. No game-account data or tokens."""
from pathlib import Path
import hashlib, io, json, re, tempfile
from threading import Lock
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse
from PIL import Image
from game_sprites import sprite_wanted,cached_rows
from board_style import effect_asset,active_skill_asset

CACHE=Path(__file__).resolve().parent/'art_cache'
MAX_BYTES=25*1024*1024
WORKERS=4
BOARD_RE=re.compile(r'holomem[-_]?board|holo[-_]?board|skill[-_]?tree|skilltree|board[-_](?:node|connector|frame|icon|effect|bg|background)|(?:node|connector)[-_]board|(?:bg|background|icon|node|connector)[-_](?:skilltree|skill[-_]?tree|holomem[-_]?board)',re.I)
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def card_token(card_id,asset_id=None):
    token=str(asset_id or card_id.removeprefix('card-'))
    return token if re.fullmatch(r'[A-Za-z0-9_-]+',token) else None
def candidates(token):
    return [f'img_card_{prefix}{token}' for prefix in ('thumb_','thumbnail_','icon_','vert_','','full_')]
def resolve(entries,token):
    exact={e.name.casefold():(group,e) for group,e in entries}
    for name in candidates(token):
        if name.casefold() in exact:return exact[name.casefold()]
    boundary=re.compile(r'(?<![a-z0-9-])'+re.escape(token.casefold())+r'(?![a-z0-9-])')
    matches=[(g,e) for g,e in entries if boundary.search(e.name.casefold()) and 'card' in e.name.casefold()
             and ('img' in e.name.casefold() or 'image' in e.name.casefold())
             and not any(x in e.name.casefold() for x in ('frame','skill','mask','effect','badge'))]
    return min(matches,key=lambda p:(not any(x in p[1].name.casefold() for x in ('thumb','icon')),len(p[1].name))) if matches else None
def card_variants(entries,cards):
    tokens={card_token(cid,asset) for cid,asset in cards}
    tokens.discard(None)
    if not tokens:return []
    pattern=re.compile(r'(?<![a-z0-9-])(?:'+'|'.join(re.escape(t.casefold()) for t in sorted(tokens,key=len,reverse=True))+r')(?![a-z0-9-])')
    return [(g,e) for g,e in entries if 'card' in e.name.casefold()
            and ('img' in e.name.casefold() or 'image' in e.name.casefold())
            and not any(x in e.name.casefold() for x in ('frame','skill','mask','effect','badge'))
            and not re.search(r'\.(?:acb|awb|usm|mp4|ogg|wav)$',e.name,re.I)
            and pattern.search(e.name.casefold())]
def board_assets(entries):
    return [(g,e) for g,e in entries if (BOARD_RE.search(e.name) or sprite_wanted(e.name) or sprite_wanted(Path(e.name).stem) or re.search(r'(?:^|[_/])ui[_-](?:700|710)(?:[_./-]|$)',e.name,re.I)) and not re.search(r'\.(?:acb|awb|usm|mp4|ogg|wav)$',e.name,re.I)]
def fingerprint(group,entry):
    return digest('|'.join((group,entry.name,str(getattr(entry,'md5','') or getattr(entry,'objectName','') or entry.url),str(getattr(entry,'size',0)))))
def read_json(path,default):
    try:return json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):return default
def atomic_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as f:
        json.dump(data,f,ensure_ascii=False);temp=Path(f.name)
    temp.replace(path)

class Artwork:
    def __init__(self):
        self.entries=None;self.lock=Lock();self.locks=[Lock() for _ in range(32)]
    def catalog_entries(self,refresh=False):
        with self.lock:
            if self.entries is not None and not refresh:return self.entries
            from holodori_asset_tools import catalog
            path=CACHE/'catalog.json';CACHE.mkdir(exist_ok=True)
            if refresh or not path.exists():
                try:
                    cat=catalog.fetch()
                    with tempfile.NamedTemporaryFile(dir=CACHE,delete=False) as f:tmp=Path(f.name)
                    try:cat.save(tmp);tmp.replace(path)
                    finally:tmp.unlink(missing_ok=True)
                except Exception:
                    if not path.exists():raise
                    cat=catalog.Catalog.load(path)
            else:cat=catalog.Catalog.load(path)
            self.entries=[('bundle',e) for e in cat.assetBundles]+[('resource',e) for e in cat.resources]
            return self.entries
    def _card_pointer(self,token):
        return CACHE/'cards'/(digest(token)+'.json')
    def cached(self,card_id,asset_id=None):
        token=card_token(card_id,asset_id)
        if not token:return None
        info=read_json(self._card_pointer(token),{})
        key=info.get('key','')
        if re.fullmatch(r'[a-f0-9]{64}',key):
            paths=self._cached_entry(key)
            if paths:return paths[0]
        # Reuse v0.2 artwork while the first new sync runs.
        path=CACHE/(digest(token)+'.png')
        return path if path.is_file() else None
    def _cached_entry(self,key):
        root=CACHE/'assets'/key
        manifest=read_json(root/'complete.json',[])
        if not isinstance(manifest,list) or not manifest:return []
        paths=[root/str(n) for n in manifest if isinstance(n,str) and Path(n).name==n and n.endswith('.png')]
        return paths if len(paths)==len(manifest) and all(p.is_file() and p.stat().st_size>0 for p in paths) else []
    def _extract(self,group,entry,raw,all_images):
        from holodori_asset_tools import crypto
        if group=='resource':
            image=Image.open(io.BytesIO(crypto.decrypt(raw,entry.name)));image.load()
            return [('image',image.copy())]
        from holodori_asset_tools.entrypoint.extract import AssetBundle
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/Path(entry.name).name;p.write_bytes(raw)
            env=AssetBundle(p,entry.name).load()
            images=[]
            for obj in env.objects:
                if obj.type.name in ('Sprite','Texture2D'):
                    try:
                        obj_data=obj.read();im=obj_data.image
                        images.append((str(getattr(obj_data,'m_Name','image')),im.copy()))
                    except Exception:continue
            if not all_images and images:return [max(images,key=lambda x:x[1].width*x[1].height)]
            return images
    def fetch_entry(self,group,entry,all_images=False):
        key=fingerprint(group,entry);lock=self.locks[int(key[:4],16)%len(self.locks)]
        with lock:
            paths=self._cached_entry(key)
            if paths:return paths,True
            if urlparse(entry.url).scheme!='https' or int(entry.size or 0)>MAX_BYTES:return [],False
            from curl_cffi import requests
            response=requests.get(entry.url,timeout=35);response.raise_for_status()
            raw=response.content
            if len(raw)>MAX_BYTES:return [],False
            images=self._extract(group,entry,raw,all_images)
            if not images:return [],False
            root=CACHE/'assets'/key;root.mkdir(parents=True,exist_ok=True);names=[]
            for i,(name,image) in enumerate(images):
                safe=re.sub(r'[^A-Za-z0-9_-]+','_',name)[:80] or 'image'
                name=f'{i:03d}_{safe}.png';path=root/name
                image=image.convert('RGBA');image.thumbnail((1024,1024) if all_images else (768,768),Image.Resampling.LANCZOS)
                tmp=path.with_suffix('.tmp');image.save(tmp,format='PNG');tmp.replace(path);names.append(name)
            atomic_json(root/'complete.json',names)
            return [root/n for n in names],False
    def get(self,card_id,asset_id=None,entries=None,force_check=False):
        token=card_token(card_id,asset_id)
        if not token:return None
        cached=self.cached(card_id,asset_id)
        if cached and not force_check:return cached
        entries=self.catalog_entries() if entries is None else entries
        match=resolve(entries,token)
        if not match:return None if force_check else cached
        g,e=match;paths,_=self.fetch_entry(g,e)
        if not paths:return None if force_check else cached
        atomic_json(self._card_pointer(token),{'key':fingerprint(g,e),'name':e.name})
        return paths[0]
    def sprite_overrides(self):
        data=read_json(CACHE/'sprite_overrides.json',{})
        return data if isinstance(data,dict) else {}
    def set_sprite(self,key,path):
        overrides=self.sprite_overrides()
        if path is None:overrides.pop(key,None)
        else:
            rel=Path(path).resolve().relative_to(CACHE.resolve())
            overrides[key]=rel.as_posix()
        atomic_json(CACHE/'sprite_overrides.json',overrides)
    def override_path(self,key,overrides):
        value=overrides.get(key)
        if not isinstance(value,str):return None
        path=(CACHE/value).resolve()
        return path if path.is_relative_to(CACHE.resolve()) and path.is_file() else None
    def exact_path(self,name):
        if not isinstance(name,str) or not re.fullmatch(r'[a-z0-9_-]+',name):return None
        path=CACHE/'exact_sprites'/(name+'.png')
        return path if path.is_file() else None
    def exact_bundle(self,name,entries):
        """Decode the dedicated named bundle; don't select an unrelated atlas sprite."""
        if not name or not re.fullmatch(r'[a-z0-9_-]+',name):return None
        matched=[(g,e) for g,e in entries if Path(e.name).stem.casefold()==name]
        if not matched:return self.exact_path(name)
        group,entry=next(((g,e) for g,e in matched if g=='bundle'),matched[0])
        key=fingerprint(group,entry);root=CACHE/'exact_sprites';root.mkdir(parents=True,exist_ok=True)
        index=read_json(root/'revisions.json',{})
        path=root/(name+'.png')
        if path.is_file() and index.get(name)==key:return path
        if urlparse(entry.url).scheme!='https' or int(entry.size or 0)>MAX_BYTES:return None
        from curl_cffi import requests
        response=requests.get(entry.url,timeout=35);response.raise_for_status()
        raw=response.content
        if len(raw)>MAX_BYTES:return None
        images=self._extract(group,entry,raw,True)
        exact=[im for obj,im in images if Path(obj).stem.casefold()==name]
        if exact:im=max(exact,key=lambda im:im.width*im.height)
        elif len(images)==1:im=images[0][1]
        elif images and name.startswith('img_card_thumb_'):
            square=[im for _,im in images if .80<=im.width/max(1,im.height)<=1.25]
            if not square:return None
            im=max(square,key=lambda im:im.width*im.height)
        else:
            # Several Unity objects can be Sprite and Texture2D views of the same image.
            # Only accept a single distinct rendered image when no object matches the name.
            unique={}
            for _,im in images:
                rgba=im.convert('RGBA')
                unique[(rgba.size,hashlib.sha256(rgba.tobytes()).hexdigest())]=im
            if len(unique)!=1:return None
            im=next(iter(unique.values()))
        im=im.convert('RGBA');im.thumbnail((1024,1024),Image.Resampling.LANCZOS)
        temp=path.with_suffix('.tmp');im.save(temp,format='PNG');temp.replace(path)
        # This method is called serially by the dedicated sync.
        index[name]=key;atomic_json(root/'revisions.json',index)
        return path
    def sync_exact_board(self,effects,cards,*,stop=None,progress=lambda *a:None,refresh=False):
        entries=self.catalog_entries(refresh=refresh)
        names=set()
        for ef in effects:
            for name in (effect_asset(ef),active_skill_asset(ef)):
                if name:
                    names.add(name);names.add(name+'_shadow')
        names.update('img_card_thumb_'+token for cid,asset in cards if (token:=card_token(cid,asset)))
        available={Path(e.name).stem.casefold() for _,e in entries}
        jobs=sorted(names&available,key=lambda n:(not n.startswith('img_skill_icon_tree_'),n))
        missing=sorted(names-available);ok=0;failed=[]
        for i,name in enumerate(jobs,1):
            if stop and stop.is_set():break
            progress(i,len(jobs),ok,len(failed),'Exact asset: '+name)
            try:path=self.exact_bundle(name,entries)
            except Exception:path=None
            if path:ok+=1
            else:failed.append(name)
        atomic_json(CACHE/'exact_sprites'/'report.json',{'ready':ok,'missing_catalog':missing,'failed':failed,'cancelled':bool(stop and stop.is_set())})
        return {'ready':ok,'missing':len(missing),'failed':len(failed)}
    def gallery(self):
        rows=read_json(CACHE/'board_index.json',{})
        out=[]
        for name,key in sorted(rows.items()):
            if not isinstance(key,str) or not re.fullmatch(r'[a-f0-9]{64}',key):continue
            for path in self._cached_entry(key):out.append((name+' / '+path.stem,path))
        exact=[('Exact CDN / '+p.stem,p) for p in sorted((CACHE/'exact_sprites').glob('*.png'))]
        return exact+cached_rows(CACHE)+out
    def sync(self,cards,progress=lambda *args:None,on_card=lambda *args:None,stop=None,refresh=True):
        """Cache all master cards and matching board image bundles, with bounded parallelism."""
        entries=self.catalog_entries(refresh=refresh)
        board=board_assets(entries)
        primary=set()
        for cid,asset in cards:
            token=card_token(cid,asset)
            match=resolve(entries,token) if token else None
            if match:primary.add(fingerprint(*match))
        board_keys={fingerprint(g,e) for g,e in board}
        variants=[(g,e) for g,e in card_variants(entries,cards) if fingerprint(g,e) not in primary|board_keys]
        total=len(cards)+len(board)+len(variants)
        jobs=[('card',cid,asset) for cid,asset in cards]+[('board',g,e) for g,e in board]+[('variant',g,e) for g,e in variants]
        index=read_json(CACHE/'board_index.json',{});done=ok=failed=0
        progress(0,total,0,0,'Preparing artwork')
        def run(job):
            kind,a,b=job
            if kind=='card':
                path=self.get(a,b,entries=entries,force_check=True)
                # Missing current artwork counts as unavailable; old files remain on disk.
                return kind,a,path
            paths,_=self.fetch_entry(a,b,all_images=(kind=='board'))
            return kind,b.name,fingerprint(a,b) if paths else None
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            iterator=iter(jobs);pending={}
            def fill():
                while len(pending)<WORKERS and not (stop and stop.is_set()):
                    job=next(iterator,None)
                    if job is None:break
                    pending[pool.submit(run,job)]=job
            fill()
            while pending:
                future=next(as_completed(tuple(pending)));job=pending.pop(future)
                try:kind,name,result=future.result()
                except Exception:
                    kind,a,b=job;name=a if kind=='card' else b.name;result=None
                done+=1
                if result:
                    ok+=1
                    if kind=='card':on_card(name,result)
                    elif kind=='board':
                        index[name]=result;atomic_json(CACHE/'board_index.json',index)
                else:failed+=1
                progress(done,total,ok,failed,str(name))
                fill()
        return {'done':done,'total':total,'ready':ok,'unavailable':failed,'board_assets':len(board),'card_variants':len(variants),'cancelled':bool(stop and stop.is_set())}
