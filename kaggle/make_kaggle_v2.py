"""Writes kaggle/dental_cad_kaggle_v2.ipynb: the v2 GPU server notebook for Kaggle.

Same cells as make_colab_v2.py (ngrok first, verified Cloudflare http2, localhost.run fallback, own-session server
and tunnel, watchdog); only the intro, the GPU message and the file/secret loading differ.
Run after editing either generator: python kaggle/make_kaggle_v2.py
"""
import json
import os

from make_colab_v2 import CELLS as COLAB_CELLS
from make_notebook import to_nb

INTRO = """# Dental CAD POC: GPU segmentation server on Kaggle (v2)

Runs the POC's segmentation model (DilatedToothSegNet, **epoch 35 checkpoint only**) on a free Kaggle GPU.
The app on your PC sends one scan at a time here and gets the labels back. Your PC exposes nothing to the internet;
every request needs your secret token. You do **not** need a Kaggle API token for this notebook.

## Before you start (once)
1. **Kaggle account** with a verified phone number (Settings > Phone verification); without it there is no GPU or internet.
2. **Dataset**: Datasets > New Dataset, name it **dental-cad-gpu**, upload `dental_gpu_code.zip` (from
   `D:\\Dental-cad-poc\\kaggle\\`) and `epoch=35-step=21104.ckpt` (from `D:\\Dental-cad-poc\\models\\`).
   To update the zip later: open the dataset > New Version.
3. **ngrok** (free, reliable tunnel): sign up at https://dashboard.ngrok.com/signup and copy your authtoken from
   https://dashboard.ngrok.com/get-started/your-authtoken. Optional: claim your one free static domain at
   https://dashboard.ngrok.com/domains (e.g. `something.ngrok-free.app`); then the address never changes.
4. **Secrets** (in this notebook: Add-ons > Secrets): add `REMOTE_SEG_TOKEN` (same value as in `D:\\Dental-cad-poc\\.env`),
   `NGROK_AUTHTOKEN`, and optionally `NGROK_DOMAIN` (without https://). Tick **Attached** for each.

## Every time
1. Right-hand panel > **Session options**: **Accelerator = GPU T4 x2**, **Internet = On**.
   **Input > Add Input**: your `dental-cad-gpu` dataset.
2. **Run All.**
3. Wait for **Step 7**: it prints one command. Paste it in PowerShell on your PC, inside `D:\\Dental-cad-poc`.
4. When the PC says **READY**, use the app (or press Retry on a stopped case). Keep this tab open.
5. If **Step 8** prints a **NEW ADDRESS**, run the new command it shows on your PC.

When you are done: **Run > Stop session** (saves your ~30 GPU hours a week)."""

FILES = """WORK = '/kaggle/working'
# Kaggle mounts datasets under /kaggle/input/<name> or /kaggle/input/datasets/<user>/<name>, and may unpack the zip.
print('files in /kaggle/input:'); subprocess.run('find /kaggle/input -maxdepth 6 | head -40', shell=True)
ckpts = sorted(glob.glob('/kaggle/input/**/*.ckpt', recursive=True))
assert ckpts, 'No .ckpt file found: Input > Add Input > your dental-cad-gpu dataset.'
# Kaggle may rename it (e.g. epoch35-step21104.ckpt); the server checks epoch 35, step 21104 and the SHA-256 itself
CKPT = next((c for c in ckpts if '35' in os.path.basename(c) and '21104' in os.path.basename(c)), ckpts[0])
CODE = WORK + '/code'
subprocess.run(['rm', '-rf', CODE])
zips = sorted(glob.glob('/kaggle/input/**/dental_gpu_code*.zip', recursive=True))
if zips:
    zipfile.ZipFile(zips[-1]).extractall(CODE)
else:  # Kaggle unpacked the zip during upload
    servers = sorted(glob.glob('/kaggle/input/**/seg_server.py', recursive=True))
    assert servers, 'dental_gpu_code.zip (or its unpacked files) not found in the dataset.'
    subprocess.run(['cp', '-r', os.path.dirname(servers[-1]), CODE], check=True)
ENGINE, SERVER = CODE + '/ai_engine', CODE + '/seg_server.py'
assert os.path.exists(SERVER) and os.path.isdir(ENGINE), os.listdir(CODE)

from kaggle_secrets import UserSecretsClient
def secret(name):
    try:
        return (UserSecretsClient().get_secret(name) or '').strip()
    except Exception:
        return ''
TOKEN = secret('REMOTE_SEG_TOKEN')
assert len(TOKEN) >= 32, 'Add-ons > Secrets: REMOTE_SEG_TOKEN missing or not attached (same value as in the PC .env).'
NGROK_AUTHTOKEN, NGROK_DOMAIN = secret('NGROK_AUTHTOKEN'), secret('NGROK_DOMAIN')
print('ngrok token:', 'found' if NGROK_AUTHTOKEN else 'NOT set (Cloudflare / localhost.run will be tried instead)')
print('checkpoint:', CKPT)
print('code      :', zips[-1] if zips else CODE)
print('Stop button support on this server:', 'do_DELETE' in open(SERVER).read())"""


def kaggle_cells():
    cells = [("md", INTRO)]
    for kind, src in COLAB_CELLS[1:]:
        if kind == "md" and src.startswith("## Step 2."):
            src = "## Step 2. Find the dataset files and the secrets"
        elif kind == "code" and "google.colab" in src:
            src = FILES
        src = (src.replace("WORK = '/content/work'\nos.makedirs(WORK, exist_ok=True)", "os.makedirs('/kaggle/working', exist_ok=True)")
                  .replace("No GPU. Runtime > Change runtime type > T4 GPU, then Runtime > Run all again.",
                           "No GPU. Session options > Accelerator > GPU T4 x2 (needs a phone-verified account), then Run All.")
                  .replace("Keeps Colab's own PyTorch", "Keeps Kaggle's own PyTorch"))
        cells.append((kind, src))
    return cells


if __name__ == "__main__":
    nb = to_nb(kaggle_cells())
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dental_cad_kaggle_v2.ipynb")
    with open(path, "w") as f:
        json.dump(nb, f, indent=1)
    print("wrote", path)
