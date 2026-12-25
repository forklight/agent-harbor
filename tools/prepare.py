#!/usr/bin/env python3
"""Render a new deployment without starting services or copying private state."""
import argparse,base64,ipaddress,json,os,re,shutil
from pathlib import Path
from zoneinfo import ZoneInfo

def read_env(p):
    result={}
    for line in p.read_text().splitlines():
        line=line.strip()
        if not line or line.startswith('#'):continue
        if '=' not in line:raise ValueError('Expected KEY=value in .env')
        k,v=line.split('=',1)
        if not re.fullmatch(r'[A-Z][A-Z0-9_]*',k):raise ValueError('Invalid environment key')
        if len(v)>1 and v[0]==v[-1] and v[0] in '\"\'':v=v[1:-1]
        if k in result:raise ValueError('Duplicate environment key')
        result[k]=v
    return result

MODES=('direct','shadowsocks')

def egress_mode(env):
    # A .env written before direct mode existed has no EGRESS_MODE and always used Shadowsocks.
    mode=env.get('EGRESS_MODE','shadowsocks')
    if mode not in MODES:raise ValueError('EGRESS_MODE must be direct or shadowsocks')
    return mode

def render(root,env):
    mode=egress_mode(env)
    if not 1<=int(env['EGRESS_SERVER_PORT'])<=65535:raise ValueError('Invalid TCP port')
    if env.get('SS_METHOD')!='2022-blake3-aes-128-gcm':raise ValueError('This recipe expects the recorded Shadowsocks-2022 method')
    if mode=='shadowsocks':
        ip=str(ipaddress.IPv4Address(env['EGRESS_SERVER_IP']))
        if len(base64.b64decode(env['SS_PASSWORD'],validate=True))!=16:raise ValueError('SS_PASSWORD must encode exactly 16 bytes')
    elif env['EGRESS_SERVER_IP'] or env['SS_PASSWORD']:
        raise ValueError('Direct mode does not use a proxy; leave EGRESS_SERVER_IP and SS_PASSWORD empty')
    dns_ip=str(ipaddress.IPv4Address(env['DNS_UPSTREAM_IP']))
    dns_port=int(env['DNS_UPSTREAM_PORT'])
    if not 1<=dns_port<=65535:raise ValueError('Invalid DNS TCP port')
    ZoneInfo(env['SANDBOX_TZ'])
    file_root=Path(env.get('FILE_MANAGER_PATH','/config/projects'))
    if file_root == Path('/config') or not file_root.is_relative_to('/config') or '..' in file_root.parts:
        raise ValueError('FILE_MANAGER_PATH must be an absolute directory below /config')
    if file_root.is_relative_to('/config/.harbor-accounts'):
        raise ValueError('FILE_MANAGER_PATH cannot expose private account files')
    if env.get('EXPECTED_EGRESS_IP'):ipaddress.IPv4Address(env['EXPECTED_EGRESS_IP'])
    uid,gid=int(env['SANDBOX_UID']),int(env['SANDBOX_GID'])
    if uid<=0 or gid<=0:raise ValueError('Desktop UID/GID must be non-root')
    for key in ['WEBTOP_IMAGE','SINGBOX_IMAGE','FIREWALL_BASE_IMAGE']:
        if not re.search(r'@sha256:[0-9a-f]{64}$',env[key]):raise ValueError(key+' must be digest-pinned')
    if mode=='direct':
        cfg=json.loads((root/'config/sing-box.direct.template.json').read_text())
    else:
        cfg=json.loads((root/'config/sing-box.template.json').read_text())
        cfg['outbounds'][0].update(server=ip,server_port=int(env['EGRESS_SERVER_PORT']),method=env['SS_METHOD'],password=env['SS_PASSWORD'])
    cfg['dns']['servers'][0].update(server=dns_ip,server_port=dns_port)
    return json.dumps(cfg,indent=2)+'\n'

def prepare(root,config_only=False,data=None,target=None):
    env=read_env(root/'.env')
    rendered=render(root,env)
    uid,gid=int(env['SANDBOX_UID']),int(env['SANDBOX_GID'])
    file_root=Path(env.get('FILE_MANAGER_PATH','/config/projects'))
    data=data or root/'webtop-data'
    if not config_only and data.exists() and any(data.iterdir()):
        raise ValueError('webtop-data is not empty; refusing to overwrite an existing desktop. Use --config-only only for a deliberate proxy edit.')
    target=target or root/'config/sing-box.json'
    # Keep the inode stable when this file is already bind-mounted.
    target.parent.mkdir(exist_ok=True)
    with os.fdopen(os.open(target,os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600),'w') as output:
        os.fchmod(output.fileno(),0o600)
        output.truncate(0)
        output.write(rendered)
    (root/'.env').chmod(0o600)
    if not config_only:
        data.mkdir(mode=0o700,exist_ok=True)
        shutil.copytree(root/'seed/home',data,dirs_exist_ok=True)
        (data/'.cache').mkdir(mode=0o700,exist_ok=True)
        downloads = file_root / 'Downloads'
        (data / downloads.relative_to('/config')).mkdir(mode=0o700, parents=True, exist_ok=True)
        # Both native save dialogs and Chromium can discover the XDG Downloads location.
        xdg_path = re.sub(r'([\\`"$])', r'\\\1', str(downloads))
        (data / '.config/user-dirs.dirs').write_text(f'XDG_DOWNLOAD_DIR="{xdg_path}"\n')
        bookmarks = data / '.config/gtk-3.0/bookmarks'
        bookmarks.parent.mkdir(exist_ok=True)
        bookmarks.write_text(f'{downloads.as_uri()} Downloads\n')
        public=data/'.local/share/sandbox';public.mkdir(parents=True,exist_ok=True)
        (public / 'chrome-downloads.json').write_text(
            json.dumps({'DefaultDownloadDirectory': str(downloads)}) + '\n'
        )
        for src in [root/'apps.lock.json',root/'claude-update.lock.json',root/'devtools.lock.json',root/'policies/chrome-managed.json']:
            shutil.copy2(src,public/src.name)
        shutil.copy2(root/'seed/home/.local/share/applications/claude-pa.desktop',public/'claude-pa.desktop')
        lib=data/'.local/lib/sandbox';lib.mkdir(parents=True,exist_ok=True)
        for name in ['install-proot-app.py', 'install-secret-service.sh', 'update-claude.py', 'install-devtools.py']:
            shutil.copy2(root/'tools'/name,lib/name)
        for p in (data/'.local/bin').iterdir():p.chmod(0o755)
        for name in ['svc-de-run', 'svc-selkies-run', 'svc-pulseaudio-run']:
            (root/'desktop'/name).chmod(0o755)
        (root/'firewall/start.sh').chmod(0o755)
        if os.geteuid()==0:
            for parent,dirs,files in os.walk(data):
                os.chown(parent,uid,gid)
                for name in files:os.chown(Path(parent)/name,uid,gid)
        elif os.getuid()!=uid:
            print('Before startup, set webtop-data ownership to UID %d GID %d.'%(uid,gid))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--config-only',action='store_true',help='Render proxy configuration without seeding a new home')
    args=parser.parse_args()
    prepare(args.root.resolve(),args.config_only)
    print('Prepared configuration. No services were started; no secret values were printed.')

if __name__=='__main__':main()
