"""Public CDN artwork only; no account tokens or account requests."""
from pathlib import Path
import hashlib, io, re, tempfile
from threading import Lock
from urllib.parse import urlparse
from PIL import Image

CACHE=Path(__file__).resolve().parent/'art_cache'
MAX_BYTES=25*1024*1024

def candidates(token):
    return [f'img_card_{prefix}{token}' for prefix in ('thumb_','thumbnail_','icon_','','full_')]

def resolve(entries,token):
    exact={e.name.casefold():(group,e) for group,e in entries}
    for name in candidates(token):
        if name.casefold() in exact:return exact[name.casefold()]
    # Only use card image assets with the exact card token, not another card.
    boundary=re.compile(r'(?<![a-z0-9-])'+re.escape(token.casefold())+r'(?![a-z0-9-])')
    matches=[(g,e) for g,e in entries if boundary.search(e.name.casefold()) and 'card' in e.name.casefold()
             and ('img' in e.name.casefold() or 'image' in e.name.casefold())
             and not any(x in e.name.casefold() for x in ('frame','skill','mask','effect','badge'))]
    return min(matches,key=lambda p:(not any(x in p[1].name.casefold() for x in ('thumb','icon')),len(p[1].name))) if matches else None

class Artwork:
    def __init__(self):
        self.entries=None;self.lock=Lock()
    def get(self,card_id,asset_id=None):
        token=str(asset_id or card_id.removeprefix('card-'))
        if not re.fullmatch(r'[A-Za-z0-9_-]+',token):return None
        CACHE.mkdir(exist_ok=True)
        path=CACHE/(hashlib.sha256(token.encode()).hexdigest()+'.png')
        if path.exists():return path
        with self.lock:
            if path.exists():return path
            from holodori_asset_tools import catalog,crypto
            from curl_cffi import requests
            if self.entries is None:
                cat=catalog.fetch()
                self.entries=[('bundle',e) for e in cat.assetBundles]+[('resource',e) for e in cat.resources]
            match=resolve(self.entries,token)
            if not match:return None
            group,entry=match
            if urlparse(entry.url).scheme!='https' or int(entry.size or 0)>MAX_BYTES:return None
            response=requests.get(entry.url,timeout=30)
            response.raise_for_status()
            raw=response.content
            if len(raw)>MAX_BYTES:return None
            if group=='resource':
                image=Image.open(io.BytesIO(crypto.decrypt(raw,entry.name)))
                image.load()
            else:
                from holodori_asset_tools.entrypoint.extract import AssetBundle
                with tempfile.TemporaryDirectory() as tmp:
                    p=Path(tmp)/Path(entry.name).name;p.write_bytes(raw)
                    env=AssetBundle(p,entry.name).load()
                    images=[]
                    for obj in env.objects:
                        if obj.type.name in ('Sprite','Texture2D'):
                            try:
                                im=obj.read().image
                                images.append(im.copy())
                            except Exception:continue
                    if not images:return None
                    image=max(images,key=lambda im:im.width*im.height)
            image=image.convert('RGBA');image.thumbnail((512,512),Image.Resampling.LANCZOS)
            tmp=path.with_suffix('.tmp');image.save(tmp,format='PNG');tmp.replace(path)
            return path
