"""Writes kaggle/dental_cad_gpu_segmentation.ipynb (run once after editing the cells below)."""
import json
import os

CELLS = [
("md", """# Dental CAD POC: GPU segmentation server

Runs the POC's segmentation (DilatedToothSegNet, **epoch 35** checkpoint only) on this Kaggle GPU for the app on your PC.
The PC sends one scan at a time and fetches the labels back; the PC exposes nothing to the internet.

Before running (Settings panel on the right): **Accelerator = GPU T4 x2**, **Internet = On**,
**Add Input** = your `dental-cad-gpu` dataset, **Add-ons > Secrets**: `REMOTE_SEG_TOKEN` attached.
Then **Run All**. Keep this tab open while you segment. Full steps: `docs/KAGGLE_GPU.md`."""),
("code", """# 1. Find the uploaded files and the token
import glob, hashlib, os, subprocess, sys, time, zipfile
WORK = '/kaggle/working/dental'
os.makedirs(WORK, exist_ok=True)

def find(pattern):
    hits = sorted(glob.glob('/kaggle/input/**/' + pattern, recursive=True))
    return hits[0] if hits else None

# Kaggle may rename the file on upload (e.g. '=' -> '-'), so take any .ckpt; the server checks epoch 35,
# step 21104 and the SHA-256 before it starts, so a wrong file is refused there.
ckpts = sorted(glob.glob('/kaggle/input/**/*.ckpt', recursive=True))
print('files in /kaggle/input:'); subprocess.run('find /kaggle/input -maxdepth 6 | head -40', shell=True)
assert ckpts, 'No .ckpt file found: add the dental-cad-gpu dataset (right panel > Input > Add Input)'
CKPT = next((c for c in ckpts if '35' in os.path.basename(c) and '21104' in os.path.basename(c)), ckpts[0])
code_zip = find('dental_gpu_code.zip')
if code_zip:
    zipfile.ZipFile(code_zip).extractall(WORK)
    CODE = WORK
else:  # Kaggle unpacked the zip during upload
    init = find('dental_ai/__init__.py')
    assert init, 'dental_gpu_code.zip (or its unpacked folder) not found in the dataset'
    CODE = os.path.dirname(os.path.dirname(os.path.dirname(init)))
    subprocess.run(['cp', '-r', CODE + '/.', WORK], check=True)
    CODE = WORK
ENGINE = os.path.join(CODE, 'ai_engine')
SERVER = os.path.join(CODE, 'seg_server.py')
assert os.path.exists(SERVER) and os.path.isdir(ENGINE), os.listdir(CODE)

from kaggle_secrets import UserSecretsClient
TOKEN = UserSecretsClient().get_secret('REMOTE_SEG_TOKEN').strip()
assert len(TOKEN) >= 32, 'REMOTE_SEG_TOKEN must be at least 32 characters (same value as in the PC .env)'
print('checkpoint:', CKPT)
print('code:', CODE)"""),
("code", """# 2. GPU check (PyTorch 2.15 dropped the P100; use GPU T4 x2)
import torch
print('python', sys.version.split()[0], '| torch', torch.__version__, '| CUDA available:', torch.cuda.is_available())
assert torch.cuda.is_available(), 'No GPU: Settings > Accelerator > GPU T4 x2'
print('GPU:', torch.cuda.get_device_name(0))"""),
("code", """# 3. Install the engine's pinned libraries (keeps Kaggle's own torch build, which matches its GPU driver)
TORCH_PIN = 'torch==' + torch.__version__
open('/tmp/constraints.txt', 'w').write(TORCH_PIN + '\\n')
PINNED = ['numpy==2.5.5', 'scipy==1.18.1', 'trimesh==5.2.3', 'pyfqmr==0.5.0', 'lightning==2.6.6', 'torchmetrics', 'tqdm']
r = subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-c', '/tmp/constraints.txt', *PINNED])
if r.returncode != 0:
    print('Pinned versions not available for this Python; installing the closest versions (recorded below).')
    subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-c', '/tmp/constraints.txt',
                    'numpy', 'scipy', 'trimesh==5.2.3', 'pyfqmr', 'lightning', 'torchmetrics', 'tqdm'], check=True)
out = subprocess.run([sys.executable, '-c', 'import numpy, scipy, trimesh, pyfqmr, lightning, torch; '
                      'print(\"numpy\", numpy.__version__, \"scipy\", scipy.__version__, \"trimesh\", trimesh.__version__, '
                      '\"lightning\", lightning.__version__, \"torch\", torch.__version__)'], capture_output=True, text=True)
print(out.stdout or out.stderr)"""),
("code", """# 4. Start the segmentation server (checks epoch 35 / step 21104 / SHA-256 before it listens)
PORT = 8765
import socket
if socket.socket().connect_ex(('127.0.0.1', PORT)) == 0:
    raise SystemExit('The server is already running from an earlier run of this cell; go on with cell 5.')
LOG = open('/kaggle/working/seg_server.log', 'w')
server = subprocess.Popen([sys.executable, '-u', SERVER, '--ckpt', CKPT, '--engine', ENGINE, '--port', str(PORT)],
                          env={**os.environ, 'REMOTE_SEG_TOKEN': TOKEN}, stdout=LOG, stderr=subprocess.STDOUT,
                          start_new_session=True)  # own session: stopping a cell no longer kills the server
for _ in range(180):
    time.sleep(1)
    text = open('/kaggle/working/seg_server.log').read()
    if 'SERVER_READY' in text or server.poll() is not None:
        break
print(text[-2000:])
assert server.poll() is None and 'SERVER_READY' in text, 'server did not start; see the log above'"""),
("code", """# 5. Self-test on the GPU: segment the bundled sample scan and compare with the PC (CPU) result
import io, json, urllib.request
import numpy as np
sys.path.insert(0, ENGINE)
def call(method, path, data=None):
    req = urllib.request.Request(f'http://127.0.0.1:{PORT}' + path, data=data, method=method,
                                 headers={'Authorization': 'Bearer ' + TOKEN})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()
print(json.loads(call('GET', '/health')))
sample = os.path.join(CODE, 'selftest', 'scan1_lower.stl')
expected = os.path.join(CODE, 'selftest', 'scan1_lower_cpu_labels.npz')
if os.path.exists(sample) and os.path.exists(expected):
    import trimesh
    m = trimesh.load(sample, force='mesh'); m.merge_vertices()
    buf = io.BytesIO(); np.savez_compressed(buf, V=np.asarray(m.vertices, float), F=np.asarray(m.faces), jaw=np.array('lower'))
    t0 = time.time()
    jid = json.loads(call('POST', '/jobs', buf.getvalue()))['id']
    while (st := json.loads(call('GET', f'/jobs/{jid}')))['status'] not in ('done', 'failed'):
        time.sleep(2)
    assert st['status'] == 'done', st
    z = np.load(io.BytesIO(call('GET', f'/jobs/{jid}/result')))
    ref = np.load(expected)
    same = float((z['labels'] == ref['labels']).mean())
    same_raw = float((z['labels_raw'] == ref['labels_raw']).mean())
    meta = json.loads(z['meta_json'].tobytes())
    gpu_teeth = sorted(t['fdi'] for t in meta['teeth']); cpu_teeth = sorted(int(x) for x in ref['teeth_fdi'])
    print(f'GPU time {time.time() - t0:.0f} s for one scan ({meta[\"summary\"][\"forward_passes\"]} model passes)')
    print(f'faces with the same label as the PC CPU run: {same:.4%} (raw labels {same_raw:.4%})')
    print('teeth found  GPU:', gpu_teeth)
    print('             CPU:', cpu_teeth)
    print('orientation  GPU:', meta['summary']['orientation']['candidate'], ' CPU:', str(ref['orientation_candidate']))
else:
    print('No self-test files in the dataset; skipped.')"""),
("code", """# 6. Open a secure tunnel. First choice: Cloudflare quick tunnel (no account, HTTPS). Kaggle shares its
#    internet address with many users, so Cloudflare sometimes answers 429 (too many tunnels): we retry, then fall
#    back to localhost.run (no account, HTTPS, over SSH). Every request still needs the secret token.
import re, stat, urllib.request
CF = '/kaggle/working/cloudflared'
if not os.path.exists(CF):
    urllib.request.urlretrieve('https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64', CF)
    os.chmod(CF, os.stat(CF).st_mode | stat.S_IEXEC)

def start_tunnel(cmd, logname, pattern, wait=60, ready=None):
    log = f'/kaggle/working/{logname}'
    p = subprocess.Popen(cmd, stdout=open(log, 'w'), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         start_new_session=True)
    for _ in range(wait):
        time.sleep(1)
        text = open(log).read()
        m = re.search(pattern, text)
        if m and (ready is None or ready in text):  # Cloudflare prints the address before the tunnel is live
            return p, m.group(0)
        if p.poll() is not None:
            break
    p.kill()
    print(open(log).read()[-400:])
    return None, None

URL = None
for attempt, pause in enumerate([0, 20, 40, 60]):
    time.sleep(pause)
    print(f'Cloudflare attempt {attempt + 1}...')
    # http2 (TCP): QUIC/UDP is often blocked on Colab/Kaggle and the address then never goes live (2026-12-15)
    tunnel, URL = start_tunnel([CF, 'tunnel', '--no-autoupdate', '--protocol', 'http2', '--url', f'http://127.0.0.1:{PORT}'],
                               'tunnel.log', r'https://[a-z0-9-]+\\.trycloudflare\\.com', ready='Registered tunnel connection')
    if URL:
        break
if not URL:
    print('Cloudflare unavailable; using localhost.run instead')
    subprocess.run('mkdir -p ~/.ssh && (test -f ~/.ssh/id_ed25519 || ssh-keygen -q -t ed25519 -N "" -f ~/.ssh/id_ed25519)', shell=True)
    tunnel, URL = start_tunnel(['ssh', '-o', 'StrictHostKeyChecking=accept-new', '-o', 'ServerAliveInterval=30',
                                '-R', f'80:127.0.0.1:{PORT}', 'nokey@localhost.run'],
                               'tunnel.log', r'https://[a-z0-9.-]+\\.lhr\\.life')
assert URL, 'No tunnel could be opened; run this cell again in a few minutes'
print('=' * 78)
print('Tunnel address:', URL)
print()
print('On your PC, in PowerShell inside D:\\\\Dental-cad-poc, run:')
print(f'  docker compose exec worker-cpu-seg python -m app.scripts.remote_seg set-url {URL}')
print('=' * 78)"""),
("code", """# 7. Keep the session busy and report the server state every minute. Leave this cell running;
#    stop the session (Run > Stop session) when you are done.
while True:
    try:
        h = json.loads(call('GET', '/health'))
        print(time.strftime('%H:%M:%S'), 'server OK | busy:', h['busy'], '| queued:', h['queued'],
              '| tunnel alive:', tunnel.poll() is None)
    except Exception as e:
        print(time.strftime('%H:%M:%S'), 'server NOT answering:', e)
    time.sleep(60)"""),
]


def to_nb(cells):
    out = []
    for kind, src in cells:
        lines = src.splitlines(keepends=True)
        if kind == "md":
            out.append({"cell_type": "markdown", "metadata": {}, "source": lines})
        else:
            out.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": lines})
    return {"cells": out, "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"},
                                       "language_info": {"name": "python"},
                                       "kaggle": {"accelerator": "nvidiaTeslaT4", "isInternetEnabled": True,
                                                  "isGpuEnabled": True}},
            "nbformat": 4, "nbformat_minor": 5}


if __name__ == "__main__":
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dental_cad_gpu_segmentation.ipynb")
    with open(path, "w") as f:
        json.dump(to_nb(CELLS), f, indent=1)
    print("wrote", path)
