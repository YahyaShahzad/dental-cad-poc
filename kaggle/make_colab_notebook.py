"""Writes kaggle/dental_cad_colab_segmentation.ipynb: the Kaggle GPU server notebook adapted for Google Colab.

Reuses the cells of make_notebook.py (same server, checks, self-test and tunnel) and replaces only the
Kaggle-specific parts: input files come from a Google Drive folder, the token from Colab Secrets.
Run once after editing either generator: py -3 kaggle/make_colab_notebook.py
"""
import json
import os

from make_notebook import CELLS, to_nb

DRIVE_DIR = "dental-cad-gpu"

INTRO = f"""# Dental CAD POC: GPU segmentation server (Google Colab backup)

Same server as the Kaggle notebook: DilatedToothSegNet, **epoch 35** checkpoint only. Use it when Kaggle has no GPU.
The PC sends one scan at a time and fetches the labels back; the PC exposes nothing to the internet.

Before running:
- **Runtime > Change runtime type > T4 GPU**.
- Google Drive folder **My Drive/{DRIVE_DIR}** containing `dental_gpu_code.zip` and `epoch=35-step=21104.ckpt`.
- **Secrets** (key icon, left bar): `REMOTE_SEG_TOKEN` = the same token as on the PC, with **Notebook access** on.

Then **Runtime > Run all** and allow Drive access when asked. Keep this tab open while you segment.
Full steps: `docs/KAGGLE_GPU.md` (Colab section)."""

FILES = f"""# 1. Mount Google Drive, find the uploaded files and the token
import glob, hashlib, os, subprocess, sys, time, zipfile
from google.colab import drive, userdata
drive.mount('/content/drive')
SRC = '/content/drive/MyDrive/{DRIVE_DIR}'
assert os.path.isdir(SRC), 'Create the Drive folder My Drive/{DRIVE_DIR} and upload the two files into it'
WORK = '/content/work/dental'
os.makedirs(WORK, exist_ok=True)
print('files in', SRC); subprocess.run(['ls', '-la', SRC])

# Take any .ckpt; the server checks epoch 35, step 21104 and the SHA-256 before it starts.
ckpts = sorted(glob.glob(SRC + '/**/*.ckpt', recursive=True))
assert ckpts, 'No .ckpt file in My Drive/{DRIVE_DIR}'
CKPT = next((c for c in ckpts if '35' in os.path.basename(c) and '21104' in os.path.basename(c)), ckpts[0])
code_zip = sorted(glob.glob(SRC + '/**/dental_gpu_code.zip', recursive=True))
assert code_zip, 'dental_gpu_code.zip not found in My Drive/{DRIVE_DIR}'
zipfile.ZipFile(code_zip[0]).extractall(WORK)
CODE = WORK
ENGINE = os.path.join(CODE, 'ai_engine')
SERVER = os.path.join(CODE, 'seg_server.py')
assert os.path.exists(SERVER) and os.path.isdir(ENGINE), os.listdir(CODE)

try:
    TOKEN = (userdata.get('REMOTE_SEG_TOKEN') or '').strip()
except Exception as e:  # secret missing, access not granted, or the request timed out
    print('Colab secret not available (' + type(e).__name__ + '); paste the token in the hidden box below.')
    from getpass import getpass
    TOKEN = getpass('REMOTE_SEG_TOKEN: ').strip()
assert len(TOKEN) >= 32, 'REMOTE_SEG_TOKEN must be at least 32 characters (same value as on the PC)'
print('checkpoint:', CKPT)
print('code:', CODE)"""

SET_URL = ("docker compose -p dental-cad-local-dev exec worker-cpu-seg "
           "python -m app.scripts.remote_seg set-url")


def colab_cells():
    cells = [("md", INTRO), ("code", FILES)]
    for kind, src in CELLS[2:]:
        src = (src.replace("/kaggle/working", "/content/work")
                  .replace("PyTorch 2.15 dropped the P100; use GPU T4 x2", "Runtime > Change runtime type > T4 GPU")
                  .replace("Settings > Accelerator > GPU T4 x2", "Runtime > Change runtime type > T4 GPU")
                  .replace("keeps Kaggle's own torch build", "keeps Colab's own torch build")
                  .replace("Kaggle shares its", "Colab shares its")
                  .replace("stop the session (Run > Stop session)", "disconnect (Runtime > Disconnect and delete runtime)"))
        if "Tunnel address:" in src:
            src = src.replace("print('On your PC, in PowerShell inside D:\\\\Dental-cad-poc, run:')",
                              "print('On your PC, in PowerShell inside the dental-cad-poc folder, run:')")
            src = src.replace("print(f'  docker compose exec worker-cpu-seg python -m app.scripts.remote_seg set-url {URL}')",
                              f"print(f'  {SET_URL} {{URL}}')")
        cells.append((kind, src))
    return cells


if __name__ == "__main__":
    nb = to_nb(colab_cells())
    nb["metadata"].pop("kaggle", None)
    nb["metadata"]["accelerator"] = "GPU"
    nb["metadata"]["colab"] = {"gpuType": "T4", "provenance": []}
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dental_cad_colab_segmentation.ipynb")
    with open(path, "w") as f:
        json.dump(nb, f, indent=1)
    print("wrote", path)
