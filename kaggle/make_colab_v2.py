"""Writes kaggle/dental_cad_colab_v2.ipynb: a clean Google Colab notebook for the GPU segmentation server.

Everything learned on 2026-12-15 is built in:
- Cloudflare quick tunnel with --protocol http2 (QUIC never went live from Colab), address used only after
  "Registered tunnel connection";
- the address is checked from the outside (public DNS over HTTPS + GET /health with the token through the tunnel)
  before it is printed; when Cloudflare fails that check, localhost.run (.lhr.life / .app.lhr.life) is used;
- server and tunnel run in their own process sessions, so stopping a cell does not kill them;
- a watchdog cell that keeps the session busy and reopens the tunnel when it dies (printing the new command);
- the PC command uses the default compose project (no -p).
Run after editing: python kaggle/make_colab_v2.py
"""
import json
import os

from make_notebook import to_nb

DRIVE_DIR = "dental-cad-gpu"

CELLS = [
("md", f"""# Dental CAD POC: GPU segmentation server on Google Colab (v2)

This notebook runs the POC's segmentation model (DilatedToothSegNet, **epoch 35 checkpoint only**) on a free Colab GPU.
The app on your PC sends one scan at a time here and gets the labels back. Your PC exposes nothing to the internet;
every request needs your secret token.

## Before you start (once)
1. **Google Drive**: make a folder **My Drive/{DRIVE_DIR}** and upload two files into it:
   `dental_gpu_code.zip` (from `D:\\Dental-cad-poc\\kaggle\\`) and `epoch=35-step=21104.ckpt` (from `D:\\Dental-cad-poc\\models\\`).
2. **ngrok** (free, reliable tunnel): sign up at https://dashboard.ngrok.com/signup, copy your authtoken from
   https://dashboard.ngrok.com/get-started/your-authtoken. Optional: on https://dashboard.ngrok.com/domains claim your one
   free static domain (e.g. `something.ngrok-free.app`); then the address never changes.
3. **Colab secrets** (key icon in the left bar, **Notebook access** on for each):
   `REMOTE_SEG_TOKEN` = the same value as in `D:\\Dental-cad-poc\\.env`; `NGROK_AUTHTOKEN` = your ngrok authtoken;
   optional `NGROK_DOMAIN` = your static domain (without https://).

## Every time
1. **Runtime > Change runtime type > T4 GPU > Save.**
2. **Runtime > Run all.** Allow Google Drive access when asked.
3. Wait for **Step 7**: it prints one command. Paste it in PowerShell on your PC, inside `D:\\Dental-cad-poc`.
4. When the PC says **READY**, use the app (or press Retry on a stopped case). Keep this tab open.
5. If **Step 8** prints a **NEW ADDRESS**, run the new command it shows on your PC.

When you are done: **Runtime > Disconnect and delete runtime** (saves your GPU hours)."""),

("md", "## Step 1. Check the GPU"),
("code", """import os, sys, subprocess, time, json, re, glob, zipfile, stat, io
import urllib.request, urllib.parse, urllib.error
import torch
print('python', sys.version.split()[0], '| torch', torch.__version__, '| CUDA:', torch.cuda.is_available())
assert torch.cuda.is_available(), 'No GPU. Runtime > Change runtime type > T4 GPU, then Runtime > Run all again.'
print('GPU:', torch.cuda.get_device_name(0))
WORK = '/content/work'
os.makedirs(WORK, exist_ok=True)"""),

("md", f"## Step 2. Load the files from Google Drive and the token\nAllow Drive access in the pop-up."),
("code", f"""from google.colab import drive, userdata
drive.mount('/content/drive')
SRC = '/content/drive/MyDrive/{DRIVE_DIR}'
assert os.path.isdir(SRC), 'Make the Drive folder My Drive/{DRIVE_DIR} and upload the two files into it.'
subprocess.run(['ls', '-la', SRC])

ckpts = sorted(glob.glob(SRC + '/**/*.ckpt', recursive=True))
assert ckpts, 'No .ckpt file in My Drive/{DRIVE_DIR}.'
# the server checks epoch 35, step 21104 and the SHA-256 itself and refuses any other checkpoint
CKPT = next((c for c in ckpts if '35' in os.path.basename(c) and '21104' in os.path.basename(c)), ckpts[0])
zips = sorted(glob.glob(SRC + '/**/dental_gpu_code*.zip', recursive=True), key=os.path.getmtime)
assert zips, 'dental_gpu_code.zip not found in My Drive/{DRIVE_DIR}.'
CODE = WORK + '/code'
subprocess.run(['rm', '-rf', CODE])
zipfile.ZipFile(zips[-1]).extractall(CODE)  # newest zip if there are several
ENGINE, SERVER = CODE + '/ai_engine', CODE + '/seg_server.py'
assert os.path.exists(SERVER) and os.path.isdir(ENGINE), os.listdir(CODE)

try:
    TOKEN = (userdata.get('REMOTE_SEG_TOKEN') or '').strip()
except Exception as e:
    print('Colab secret not available (' + type(e).__name__ + '). Paste the token in the box below.')
    from getpass import getpass
    TOKEN = getpass('REMOTE_SEG_TOKEN: ').strip()
assert len(TOKEN) >= 32, 'REMOTE_SEG_TOKEN must be at least 32 characters, the same value as in the PC .env.'

def secret(name):
    try:
        return (userdata.get(name) or '').strip()
    except Exception:
        return ''
NGROK_AUTHTOKEN, NGROK_DOMAIN = secret('NGROK_AUTHTOKEN'), secret('NGROK_DOMAIN')
print('ngrok token:', 'found' if NGROK_AUTHTOKEN else 'NOT set (Cloudflare / localhost.run will be tried instead)')
print('checkpoint:', CKPT)
print('code zip  :', zips[-1])
print('Stop button support on this server:', 'do_DELETE' in open(SERVER).read())"""),

("md", "## Step 3. Install the engine's libraries\nKeeps Colab's own PyTorch (it matches the GPU driver). Takes about a minute."),
("code", """open('/tmp/constraints.txt', 'w').write('torch==' + torch.__version__ + '\\n')
PINNED = ['numpy==2.5.5', 'scipy==1.18.1', 'trimesh==5.2.3', 'pyfqmr==0.5.0', 'lightning==2.6.6', 'torchmetrics', 'tqdm']
r = subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-c', '/tmp/constraints.txt', *PINNED])
if r.returncode != 0:
    print('Pinned versions not available here; installing the closest versions (printed below).')
    subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-c', '/tmp/constraints.txt',
                    'numpy', 'scipy', 'trimesh==5.2.3', 'pyfqmr', 'lightning', 'torchmetrics', 'tqdm'], check=True)
print(subprocess.run([sys.executable, '-c', 'import numpy, scipy, trimesh, pyfqmr, lightning, torch; '
                      'print(\"numpy\", numpy.__version__, \"scipy\", scipy.__version__, \"trimesh\", trimesh.__version__, '
                      '\"lightning\", lightning.__version__, \"torch\", torch.__version__)'],
                     capture_output=True, text=True).stdout)"""),

("md", "## Step 4. Start the segmentation server\nIt checks the checkpoint (epoch 35, step 21104, SHA-256) before it listens. It runs in its own process, so stopping a cell later does not stop it."),
("code", """PORT = 8765
SERVER_LOG = WORK + '/seg_server.log'

def call(method, path, data=None, base=None, timeout=60):
    req = urllib.request.Request((base or f'http://127.0.0.1:{PORT}') + path, data=data, method=method,
                                 headers={'Authorization': 'Bearer ' + TOKEN, 'User-Agent': 'dental-cad-check',
                                          'ngrok-skip-browser-warning': '1'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

import socket
if socket.socket().connect_ex(('127.0.0.1', PORT)) == 0:
    print('Server already running from an earlier run; reusing it.')
else:
    server = subprocess.Popen([sys.executable, '-u', SERVER, '--ckpt', CKPT, '--engine', ENGINE, '--port', str(PORT)],
                              env={**os.environ, 'REMOTE_SEG_TOKEN': TOKEN}, stdout=open(SERVER_LOG, 'w'),
                              stderr=subprocess.STDOUT, start_new_session=True)
    for _ in range(300):
        time.sleep(1)
        text = open(SERVER_LOG).read()
        if 'SERVER_READY' in text or server.poll() is not None:
            break
    print(text[-1500:])
    assert 'SERVER_READY' in text and server.poll() is None, 'The server did not start; see the log above.'
print(json.loads(call('GET', '/health')))"""),

("md", "## Step 5. Self-test on the GPU (optional, about 2 minutes)\nSegments the bundled sample scan and compares it with the PC's CPU result. Set `RUN_SELFTEST = False` to skip."),
("code", """RUN_SELFTEST = True
import numpy as np
sample, expected = CODE + '/selftest/scan1_lower.stl', CODE + '/selftest/scan1_lower_cpu_labels.npz'
if RUN_SELFTEST and os.path.exists(sample) and os.path.exists(expected):
    import trimesh
    m = trimesh.load(sample, force='mesh'); m.merge_vertices()
    buf = io.BytesIO()
    np.savez_compressed(buf, V=np.asarray(m.vertices, float), F=np.asarray(m.faces), jaw=np.array('lower'))
    t0 = time.time()
    jid = json.loads(call('POST', '/jobs', buf.getvalue()))['id']
    while (st := json.loads(call('GET', f'/jobs/{jid}')))['status'] not in ('done', 'failed', 'cancelled'):
        time.sleep(2)
    assert st['status'] == 'done', st
    z = np.load(io.BytesIO(call('GET', f'/jobs/{jid}/result')))
    ref = np.load(expected)
    meta = json.loads(z['meta_json'].tobytes())
    print(f'GPU time {time.time() - t0:.0f} s ({meta[\"summary\"][\"forward_passes\"]} model passes)')
    print(f'same label as the PC CPU run: {float((z[\"labels\"] == ref[\"labels\"]).mean()):.4%} of faces')
    print('teeth GPU:', sorted(t['fdi'] for t in meta['teeth']))
    print('teeth CPU:', sorted(int(x) for x in ref['teeth_fdi']))
else:
    print('Self-test skipped.')"""),

("md", """## Step 6. Open the tunnel (public HTTPS address)
First choice: **ngrok** (needs the `NGROK_AUTHTOKEN` secret; not throttled like the free tunnels). Without it, or if it
fails: Cloudflare quick tunnel over HTTP/2, then localhost.run. An address is used only when a check from the internet
passes (public DNS resolves the name and `/health` answers through the tunnel with your token).
To force one, set `TUNNEL = 'ngrok'`, `'cloudflare'` or `'localhost.run'`."""),
("code", """TUNNEL = 'auto'          # 'auto' | 'ngrok' | 'cloudflare' | 'localhost.run'
TUNNEL_LOG = WORK + '/tunnel.log'
CF = WORK + '/cloudflared'
if not os.path.exists(CF):
    urllib.request.urlretrieve('https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64', CF)
    os.chmod(CF, os.stat(CF).st_mode | stat.S_IEXEC)
subprocess.run('mkdir -p ~/.ssh && (test -f ~/.ssh/id_ed25519 || ssh-keygen -q -t ed25519 -N "" -f ~/.ssh/id_ed25519)', shell=True)

def _launch(cmd, pattern, ready=None, wait=90):
    p = subprocess.Popen(cmd, stdout=open(TUNNEL_LOG, 'w'), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         start_new_session=True)  # own session: survives stopping a cell
    for _ in range(wait):
        time.sleep(1)
        text = open(TUNNEL_LOG).read()
        m = re.search(pattern, text)
        if m and (ready is None or ready in text):
            return p, m.group(0)
        if p.poll() is not None:
            break
    p.kill()
    print('   tunnel log:', open(TUNNEL_LOG).read()[-300:].replace('\\n', ' | '))
    return None, None

def resolves(host):
    # Public DNS over HTTPS (Cloudflare and Google), as a home PC will see it. True / False, or None when
    # neither DNS service could be asked (then only the /health check decides).
    asked = False
    for url in (f'https://cloudflare-dns.com/dns-query?name={host}&type=A', f'https://dns.google/resolve?name={host}&type=A'):
        try:
            req = urllib.request.Request(url, headers={'accept': 'application/dns-json'})
            ans = json.loads(urllib.request.urlopen(req, timeout=10).read())
            asked = True
            if ans.get('Status') == 0 and ans.get('Answer'):
                return True
        except Exception:
            pass
    return False if asked else None

def public_ok(url, wait=120):
    host = urllib.parse.urlparse(url).hostname
    t0 = time.time()
    while time.time() - t0 < wait:
        if resolves(host) is not False:
            try:
                h = json.loads(call('GET', '/health', base=url, timeout=30))
                if h.get('ok'):
                    return True
            except Exception:
                pass
        time.sleep(5)
    print('   public check failed for', url)
    return False

def open_cloudflare():
    for attempt, pause in enumerate([0, 15, 30]):
        time.sleep(pause)
        print(f'Cloudflare attempt {attempt + 1}...')
        p, url = _launch([CF, 'tunnel', '--no-autoupdate', '--protocol', 'http2', '--url', f'http://127.0.0.1:{PORT}'],
                         r'https://[a-z0-9-]+\\.trycloudflare\\.com', ready='Registered tunnel connection')
        if url and public_ok(url):
            return p, url
        if p:
            p.kill()
    return None, None

def open_lhr():
    for attempt in range(3):
        print(f'localhost.run attempt {attempt + 1}...')
        p, url = _launch(['ssh', '-o', 'StrictHostKeyChecking=accept-new', '-o', 'ServerAliveInterval=30',
                          '-o', 'ExitOnForwardFailure=yes', '-R', f'80:127.0.0.1:{PORT}', 'nokey@localhost.run'],
                         r'https://[a-z0-9.-]+\\.lhr\\.life')
        if url and public_ok(url, wait=90):
            return p, url
        if p:
            p.kill()
        time.sleep(10)
    return None, None

NGROK = WORK + '/ngrok'

def open_ngrok():
    if not NGROK_AUTHTOKEN:
        print('ngrok skipped: no NGROK_AUTHTOKEN secret')
        return None, None
    if not os.path.exists(NGROK):
        urllib.request.urlretrieve('https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-linux-amd64.tgz', WORK + '/ngrok.tgz')
        subprocess.run(['tar', '-xzf', WORK + '/ngrok.tgz', '-C', WORK], check=True)
    subprocess.run(['pkill', '-f', NGROK + ' http'])
    for attempt in range(3):
        print(f'ngrok attempt {attempt + 1}...')
        cmd = [NGROK, 'http', str(PORT), '--authtoken', NGROK_AUTHTOKEN, '--log', 'stdout']
        if NGROK_DOMAIN:
            cmd += ['--url', 'https://' + NGROK_DOMAIN.replace('https://', '').strip('/')]
        p = subprocess.Popen(cmd, stdout=open(TUNNEL_LOG, 'w'), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             start_new_session=True)
        url = None
        for _ in range(45):
            time.sleep(1)
            try:  # ngrok's local API lists the public address
                ts = json.loads(urllib.request.urlopen('http://127.0.0.1:4040/api/tunnels', timeout=5).read())['tunnels']
                url = next((t['public_url'] for t in ts if t['public_url'].startswith('https://')), None)
            except Exception:
                pass
            if url or p.poll() is not None:
                break
        if url and public_ok(url, wait=60):
            return p, url
        print('   ngrok log:', open(TUNNEL_LOG).read()[-400:].replace('\\n', ' | '))
        p.kill()
        time.sleep(5)
    return None, None

def open_tunnel():
    order = {'auto': [open_ngrok, open_cloudflare, open_lhr], 'ngrok': [open_ngrok], 'cloudflare': [open_cloudflare],
             'localhost.run': [open_lhr]}[TUNNEL]
    for fn in order:
        p, url = fn()
        if url:
            return p, url
    return None, None

tunnel, URL = open_tunnel()
assert URL, 'No tunnel passed the public check. Wait 2 minutes and run this cell again.'
open(WORK + '/url.txt', 'w').write(URL)
print('Tunnel OK and reachable from the internet:', URL)"""),

("md", "## Step 7. Connect your PC\nCopy the command printed below and run it in PowerShell inside `D:\\Dental-cad-poc`. It must answer **READY**."),
("code", """def print_pc_command(url):
    host = urllib.parse.urlparse(url).hostname
    print('=' * 90)
    print('On your PC, in PowerShell inside D:\\\\Dental-cad-poc, run:')
    print()
    print(f'  docker compose exec worker-cpu-seg python -m app.scripts.remote_seg set-url {url}')
    print()
    print('It should print READY. Check any time with:')
    print('  docker compose exec worker-cpu-seg python -m app.scripts.remote_seg status')
    print()
    print('If it says "not reachable" / "Name or service not known", test the name on the PC:')
    print(f'  nslookup {host}            (your normal DNS)')
    print(f'  nslookup {host} 1.1.1.1    (Cloudflare DNS)')
    print("If only the second works, your PC's DNS is the problem: set TUNNEL = 'localhost.run' in Step 6 and run Steps 6-8 again.")
    print('=' * 90)

print_pc_command(URL)"""),

("md", """## Step 8. Keep this running
Checks the server and the public address every minute and keeps the Colab session busy.
If the tunnel dies it opens a new one and prints a **NEW ADDRESS** with the command to run on your PC again.
Stopping this cell does **not** stop the server or the tunnel; run it again to resume watching."""),
("code", """fails = 0
while True:
    try:
        h = json.loads(call('GET', '/health'))
        local = f"server OK | busy: {h['busy']} | queued: {h['queued']}"
    except Exception as e:
        local = f'SERVER NOT ANSWERING ({type(e).__name__}); see {SERVER_LOG}'
    try:
        json.loads(call('GET', '/health', base=URL, timeout=60))
        fails = 0
        public = 'tunnel OK'
    except Exception as e:
        fails += 1
        public = f'tunnel check failed {fails}x ({type(e).__name__})'
    print(time.strftime('%H:%M:%S'), local, '|', public, flush=True)
    if fails >= 3 or (tunnel is not None and tunnel.poll() is not None):
        print('Tunnel lost; opening a new one...')
        if tunnel is not None:
            tunnel.kill()
        tunnel, new = open_tunnel()
        if new:
            URL, fails = new, 0
            open(WORK + '/url.txt', 'w').write(URL)
            print('*' * 90)
            print('NEW ADDRESS. Run the new set-url command on your PC:')
            print_pc_command(URL)
    time.sleep(60)"""),
]


if __name__ == "__main__":
    nb = to_nb(CELLS)
    nb["metadata"].pop("kaggle", None)
    nb["metadata"]["accelerator"] = "GPU"
    nb["metadata"]["colab"] = {"gpuType": "T4", "provenance": [], "name": "dental_cad_colab_v2.ipynb"}
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dental_cad_colab_v2.ipynb")
    with open(path, "w") as f:
        json.dump(nb, f, indent=1)
    print("wrote", path)
