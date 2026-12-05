"""Opt-in installation of publisher-hosted portable Windows updates."""
import base64, hashlib, json, os, re, subprocess, sys, tempfile
from pathlib import Path
from urllib.parse import urlsplit, urljoin
from urllib.request import build_opener, HTTPRedirectHandler, Request

VERSION = '0.2.0'
DEFAULT_FEED = 'https://github.com/Zombeh2133/Holoboard-Viewer-Releases/releases/latest/download/update-manifest.json'
MAX_EXE = 250 * 1024 * 1024
APPDATA = Path(os.environ.get('LOCALAPPDATA') or Path.home())/'HoloboardViewer'

def version_key(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d{1,5}\.\d{1,5}\.\d{1,5}',value):
        raise ValueError('Invalid update version')
    return tuple(map(int,value.split('.')))

def feed_url():
    # A distributor can include a feed override beside the portable EXE.
    base=Path(sys.executable).parent if getattr(sys,'frozen',False) else Path(__file__).parent
    override=base/'update-feed.txt'
    return override.read_text(encoding='utf-8-sig').strip() if override.is_file() else DEFAULT_FEED

def secure_url(url):
    u=urlsplit(url)
    if u.scheme!='https' or not u.hostname or u.username or u.password:
        raise ValueError('Update URLs must use HTTPS without credentials')
    return url

class HTTPSOnly(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        secure_url(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def open_url(url):
    return build_opener(HTTPSOnly()).open(Request(secure_url(url),headers={'User-Agent':'HoloboardViewer/'+VERSION}),timeout=20)

def parse_manifest(doc,feed,current=VERSION):
    if not isinstance(doc,dict) or doc.get('format')!='holoboard-windows-update-v1':
        raise ValueError('Unexpected update manifest')
    version=doc.get('version')
    if version_key(version)<=version_key(current):return None
    digest=doc.get('sha256',''); size=doc.get('size')
    if not isinstance(digest,str) or not re.fullmatch('[a-fA-F0-9]{64}',digest):raise ValueError('Invalid update checksum')
    if type(size) is not int or not 1<=size<=MAX_EXE:raise ValueError('Invalid update size')
    if doc.get('file')!='Holoboard-Viewer.exe':raise ValueError('Unexpected update filename')
    # Resolve relative to the configured HTTPS publisher, not a URL in untrusted JSON.
    url=secure_url(urljoin(feed,'Holoboard-Viewer.exe'))
    return {'version':version,'sha256':digest.lower(),'size':size,'url':url,
            'notes':str(doc.get('notes',''))[:3000]}

def check():
    feed=secure_url(feed_url())
    with open_url(feed) as response:
        raw=response.read(65537)
    if len(raw)>65536:raise ValueError('Update manifest too large')
    return parse_manifest(json.loads(raw),feed)

def download(update,folder):
    folder=Path(folder)
    fd,name=tempfile.mkstemp(prefix='.holoboard-update-',suffix='.exe',dir=folder)
    dest=Path(name);digest=hashlib.sha256();count=0
    try:
        with os.fdopen(fd,'wb') as out,open_url(update['url']) as response:
            while True:
                chunk=response.read(1024*1024)
                if not chunk:break
                count+=len(chunk)
                if count>update['size']:raise ValueError('Update exceeded advertised size')
                digest.update(chunk);out.write(chunk)
            out.flush();os.fsync(out.fileno())
        if count!=update['size'] or digest.hexdigest()!=update['sha256']:
            raise ValueError('Update size or checksum mismatch')
        with dest.open('rb') as f:
            if f.read(2)!=b'MZ':raise ValueError('Update is not a Windows executable')
        return dest
    except BaseException:
        dest.unlink(missing_ok=True)
        raise

# Windows cannot replace a running executable. A separate PowerShell process
# waits for all file locks to clear, backs up the old binary and starts the new one.
# Paths travel in environment variables rather than interpolated command text.
SWAP_SCRIPT=r"""
$ErrorActionPreference = 'Stop'
$old=$env:HOLO_UPDATE_OLD
$new=$env:HOLO_UPDATE_NEW
$backup=$old+'.previous'
$log=$env:HOLO_UPDATE_LOG
$expected=$env:HOLO_UPDATE_HASH
$marker=$env:HOLO_UPDATE_MARKER
$swapped=$false
try {
    if ((Get-FileHash -LiteralPath $new -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) { throw 'Checksum mismatch before install' }
    $env:PYINSTALLER_RESET_ENVIRONMENT='1'
    $p=Start-Process -FilePath $new -ArgumentList @('--self-test', ('"' + $marker + '"')) -PassThru
    if (-not $p.WaitForExit(90000)) { Stop-Process -Id $p.Id -Force; throw 'New executable smoke test timed out' }
    if ($p.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $marker) -or (Get-Content -LiteralPath $marker -Raw) -ne 'OK') { throw 'New executable smoke test failed' }
    $deadline=(Get-Date).AddSeconds(90)
    while ($true) {
        try {
            if (Test-Path -LiteralPath $backup) { Remove-Item -LiteralPath $backup -Force }
            [System.IO.File]::Move($old,$backup)
            $swapped=$true
            break
        } catch {
            if ((Get-Date) -gt $deadline) { throw }
            Start-Sleep -Milliseconds 500
        }
    }
    [System.IO.File]::Move($new,$old)
    Start-Process -FilePath $old
    'Update installed. Previous executable retained.' | Set-Content -LiteralPath $log
} catch {
    $_.Exception.Message | Set-Content -LiteralPath $log
    if ($swapped -and (Test-Path -LiteralPath $backup)) {
        try {
            if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Force }
            [System.IO.File]::Move($backup,$old)
        } catch { $_.Exception.Message | Add-Content -LiteralPath $log }
    }
    if (Test-Path -LiteralPath $old) { Start-Process -FilePath $old }
} finally {
    Remove-Item -LiteralPath $marker -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $new -ErrorAction SilentlyContinue
}
"""

def install(update):
    if sys.platform!='win32' or not getattr(sys,'frozen',False):
        raise RuntimeError('Automatic installation is available in the Windows EXE only')
    old=Path(sys.executable).resolve()
    new=download(update,old.parent)
    APPDATA.mkdir(parents=True,exist_ok=True)
    env=os.environ.copy()
    fd,marker=tempfile.mkstemp(prefix='update-smoke-',dir=APPDATA)
    os.close(fd);Path(marker).unlink()
    env.update(HOLO_UPDATE_OLD=str(old),HOLO_UPDATE_NEW=str(new),HOLO_UPDATE_LOG=str(APPDATA/'update.log'),
               HOLO_UPDATE_HASH=update['sha256'],HOLO_UPDATE_MARKER=marker)
    powershell=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32'/'WindowsPowerShell'/'v1.0'/'powershell.exe'
    command=base64.b64encode(SWAP_SCRIPT.encode('utf-16-le')).decode('ascii')
    try:
        subprocess.Popen([str(powershell),'-NoProfile','-NonInteractive','-EncodedCommand',command],
                         env=env,creationflags=subprocess.CREATE_NO_WINDOW,
                         stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    except BaseException:
        new.unlink(missing_ok=True)
        raise
