"""Run the app's segmentation pipeline on one scan and save arrays (used by parity_check and for manual runs).
Usage: python segment_scan.py SCAN JAW CKPT OUT.npz [--force-orientation N] [--device cpu|cuda] [--mode reference|fast]
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import numpy as np
from dental_ai.checkpoint import load_checkpoint
from dental_ai.io import load_scan
from dental_ai.pipeline import Options, run_segmentation
from dental_ai.segmentation import DilatedToothSegNet

ap = argparse.ArgumentParser()
ap.add_argument('scan'); ap.add_argument('jaw'); ap.add_argument('ckpt'); ap.add_argument('out')
ap.add_argument('--force-orientation', type=int); ap.add_argument('--device')
ap.add_argument('--mode', default=os.environ.get('SEGMENTATION_MODE', 'reference'), choices=['reference', 'fast'])
a = ap.parse_args()
model = DilatedToothSegNet(load_checkpoint(a.ckpt, device=a.device), mode=a.mode)
scan = load_scan(a.scan)
res = run_segmentation(scan, a.jaw, model, Options(force_orientation=a.force_orientation))
# fl / conf are the historical nearest-centroid arrays, which scripts/parity_check.py compares with the notebook.
# The arrays the app now uses are saved under their own names.
np.savez_compressed(a.out, M=np.array(res.summary['orientation']['matrix']), lab16=res.lab16, raw16=res.lab16_raw,
                    conf16=res.conf16, fl=res.labels_baseline, conf=res.confidence_baseline, excluded=res.excluded,
                    fl_app=res.labels, fl_clean=res.labels_clean, fl_raw=res.labels_raw, conf_app=res.confidence,
                    transfer_src=res.transfer_src, transfer_dist=res.transfer_dist, margin=res.margin)
print(json.dumps({'metadata': scan.metadata, 'summary': res.summary, 'teeth': res.teeth}, indent=1, default=str))
