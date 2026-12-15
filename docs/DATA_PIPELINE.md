# Data Pipeline and AI Integration

Status: draft for approval, 2026-12-09. Legend: [F] fact, [A] assumption, [M] missing, [R] recommendation (see REFERENCE_ANALYSIS.md).

Source of truth: notebook `FYPMODEL (2).ipynb` cell 141 (latest inference), cell 143 (epoch 35 load and evaluation), cell 149 (epoch 35 baseline), and upstream `LucasKre/dilated_tooth_seg_net` @ `3c3f7c602d4765de6eb8b3e94255fff69cc733fa` (`models/`, `dataset/preprocessing.py`, `dataset/mesh_dataset.py::process_mesh`, `utils/teeth_numbering.py`).

## 1. Model architecture and imports [F]

- `DilatedToothSegmentationNetwork(num_classes=17, feature_dim=24)`; `forward(x, pos)` with `x: (B, N, 24)`, `pos: (B, N, 3)`, returns `(B, N, 17)` logits.
- Layers: `STNkd(k=24)` → 3 × `EdgeGraphConvBlock` (k=32, local_global) → `BasicPointLayer` → 3 × `DilatedEdgeGraphConvBlock` (k=32, dilation_k 200 / 900 / 1800) → global layer → `PointFeatureImportance` → 2 residual blocks → output layer.
- Pure PyTorch. **No PyTorch Geometric.** Optional CUDA op `pointnet2_ops.furthest_point_sample`; if missing, a Python fallback is used (the notebook never installs `pointnet2_ops`, so all reported results used the fallback).
- Wrapper `LitDilatedToothSegmentationNetwork` (Lightning) holds `self.model`; `save_hyperparameters()` with no args (hparams.yaml is `{}`), so `load_from_checkpoint(path)` needs no arguments.
- Notebook inference imports: `itertools, numpy, pandas, torch, trimesh, pyfqmr, plotly, scipy.spatial.cKDTree, scipy.sparse, scipy.sparse.csgraph.connected_components, sklearn.cluster.KMeans, collections.Counter`, plus `dataset.mesh_dataset.process_mesh`, `dataset.preprocessing.PreTransform`, `models.dilated_tooth_seg_network.LitDilatedToothSegmentationNetwork`.

### Behaviours that matter for integration [F]

1. `BatchNorm2d(track_running_stats=False)` in the edge-conv blocks: even in `eval()` the network normalises with **the statistics of the current batch**. Predictions for a scan change if it is batched with another scan. **Always run one scan per forward pass (B = 1).**
2. The fallback FPS starts from `torch.randint(...)`: inference is **not deterministic** unless the torch RNG is seeded before every forward pass. [R] Seed `torch.manual_seed(0)` (and CUDA) immediately before each call, and record the seed.
3. `torch.cdist(pos, pos)` on 16,000 points is a 16,000 × 16,000 matrix (~1 GB fp32, ~0.5 GB fp16) per forward pass, plus `topk(k=1800)` indices (~230 MB). Plan for ≥ 4 GB free RAM/VRAM per worker process.
4. The notebook runs inference under `torch.autocast('cuda')` (fp16) on GPU and in fp32 on CPU. CPU and GPU results can differ in a few boundary faces; parity tests must compare like with like.

## 2. Checkpoint and metadata

| Item | Value | Source |
|---|---|---|
| Selected checkpoint | `teeth3ds_runs/poc/14/epoch=35-step=21104.ckpt` | [F] cell 143 `CKPT` |
| Same weights | `teeth3ds_runs/poc/14/last.ckpt` | [F] cell 140 prints `epoch index: 35 | global_step: 21104` [A] same weights, verify by hash |
| Epoch / global step | 35 / 21104 (Lightning zero-based index, i.e. the 36th epoch) | [F] |
| Size | ~47 MB (all checkpoints in this run family are 47,374,xxx bytes) | [F] cells 127, 138 |
| Test baseline (raw, 16k faces, 240 scans) | acc 0.9422, mIoU 0.7924, Dice pooled 0.8639, per scan 0.9160, wisdom 0.632/0.370, 30/240 scans with a wrong tooth | [F] cell 149 |
| Training recipe of poc/14 | unknown | [M] cells not in notebook |
| In the uploads? | **No** | [M] |

### Correction of the latest inference cell [F]

Cell 141 currently has:

```python
CKPT = '/content/drive/MyDrive/teeth3ds_runs/poc/16/epoch=39-step=24064.ckpt'   # epoch 35
...; assert _c['epoch'] == 39, 'wrong checkpoint, not epoch 39'
```

The application will instead use:

```python
CKPT = settings.MODEL_CHECKPOINT   # .../poc14_epoch35_step21104.ckpt
ck = torch.load(CKPT, map_location='cpu', weights_only=False)
assert ck['epoch'] == 35 and ck['global_step'] == 21104, 'wrong checkpoint: expected epoch 35 / step 21104'
assert sha256(CKPT) == settings.MODEL_SHA256  # recorded once the file is received
```

The worker refuses to start if either check fails. No fallback to another epoch. I will not edit your notebook file; the corrected cell goes in `ai_engine/scripts/notebook_reference_epoch35.py` for parity testing.

## 3. Exact input construction [F]

`process_mesh(mesh, labels)` (upstream `dataset/mesh_dataset.py`) returns
`faces (F,3)`, `triangles = vertices[faces] (F,3,3)`, `vertex_normals[faces] (F,3,3)`, `face_normals (F,3)`, `labels (F,)`. At inference the notebook passes `labels = torch.zeros(F)`.

`PreTransform(classes=17)` builds `x (F, 24)`:

| Columns | Content | Normalisation (per axis i) |
|---|---|---|
| 0:3 | vertex 1 xyz | `(v − mean_i) / std_i` over mesh vertices |
| 3:6 | vertex 2 xyz | same |
| 6:9 | vertex 3 xyz | same |
| 9:12 | face centroid xyz | `(c − min_i) / (max_i − min_i)` → [0, 1] |
| 12:15 | normal of vertex 1 | `(n − nmean_i) / nstd_i` over vertex normals |
| 15:18 | normal of vertex 2 | same |
| 18:21 | normal of vertex 3 | same |
| 21:24 | face normal | `(n − fmean_i) / fstd_i` over face normals |

`pos = x[:, 9:12]`, i.e. **pos is the min-max-normalised face centroid, and it is already inside `x`**. The model receives both, as two tensors: `net(x[None], pos[None])`.

Rules for the app:

- Use `PreTransform` from the pinned upstream code unchanged. Do not reimplement the 24 features.
- Never concatenate `pos` onto `x` (that would give 27 columns and break `STNkd(k=24)`).
- `mesh.vertices` and `vertex_normals` inside `PreTransform` come from a mesh rebuilt with `trimesh.triangles.to_kwargs` (merged vertices); keep that.
- Centring: the notebook calls `probs(C16 @ M, F16)` where `C16 = V16 − V16.mean(0)` and `probs` subtracts the mean again. Keep both exactly.

## 4. Inference pipeline, step by step

Numbered as the app's pipeline; each row says what the notebook does and how the app reuses it.

| # | Step | Notebook (cell 141) [F] | App plan [R] | Prediction-changing? |
|---|---|---|---|---|
| 1 | Load | `trimesh.load(path, force='mesh'); m.merge_vertices()` | Same, for STL/PLY/OBJ. Keep `V, F` after `merge_vertices` as **the original mesh** for all transfers and exports; store its face count and a hash | No |
| 2 | Units check | Comment "units must be mm", no check | Warn if extents are outside ~[20, 120] mm (likely metres or inches); never rescale silently | No |
| 3 | Jaw | From file name, else `input()` | From upload form (pre-filled from file name, user confirms). Required | Changes FDI numbers |
| 4 | Flat-base removal | `REMOVE_BASE=None`: removes faces of the larger flat end if flat area ≥ 10 % | Keep the same auto rule, but **record** whether it fired and how many faces were removed; show it in the UI and report; allow forcing off per job. Removed faces are excluded from inference only; they still exist in the original mesh and get label 0 with status "excluded" | Yes (input geometry) |
| 5 | Simplify to 16,000 faces | `pyfqmr` aggressiveness 3, preserve_border, max_iter 2000; if > 16,000, `sample_surface_even` face subset (seed 0) | Same function, same parameters, same seed. Note: training padded meshes below 16,000 faces with zero faces; inference does not. Keep notebook behaviour | No (deterministic) |
| 6 | Orientation search | 24 proper axis rotations × {raw, PCA} = 48 candidates scored by mean max-prob, filtered by tooth fraction > 0.05; then ±10°, ±20° on each axis (12 more) | Same. Store the chosen matrix `M`, candidate name and confidence. `FORCE` becomes an optional job parameter | Chooses the frame |
| 7 | Predict | `softmax(net(x, pos))`, argmax = label, max = confidence | Same, B = 1, seeded | — |
| 8 | Optional `LOW`, `SMOOTH`, `SPLIT_INCISORS` | All off by default | Off. Exposed only as advanced job options, recorded when used | Yes |
| 9 | Connected-component clean-up `postprocess()` | Always on: keeps the largest component per tooth label, relabels smaller tooth components by neighbour vote | Keep the function unchanged. **Store raw and cleaned labels**; cleaned is shown by default (matches notebook), with a toggle "raw prediction" in the viewer and a line in the report. Needs your approval (Q4) | Yes |
| 10 | Transfer to original mesh | `cKDTree(V16[F16].mean(1)).query(V[F].mean(1))` → `fl = lab16[nn]`, `conf = conf16[nn]` | Same. Face order of the original mesh is preserved | No |
| 11 | `MIN_FACES = 100` | Labels with < 100 faces on the full mesh → gum | Keep (notebook default), recorded | Yes |
| 12 | `SWAP` | Off | Off; manual FDI correction is done through the UI and audited instead | Yes |
| 13 | FDI numbering | `fdi(c)` below | Same function | — |
| 14 | Per-tooth table | faces, mean confidence, OBB extents | Becomes `tooth_region` rows + JSON | No |
| 15 | Tooth extraction | `tooth_mesh(c)`: `Trimesh(V, F[fl == c])`, `remove_unreferenced_vertices()` | Same, original coordinates | No |
| 16 | Export | `export_tooth(fdi)` → STL | Same, plus PLY with face labels and a JSON sidecar | No |
| 17 | Visualisation | Plotly `Mesh3d`, Turbo palette, gum `#ecd5d0`, view rotated by `M` | Replaced by Three.js in the browser. The view uses `M` for the initial camera only; geometry stays in scanner coordinates | No |

### FDI mapping [F]

Upstream training tables (`utils/teeth_numbering.py`): FDI 11→8, 12→7 … 18→1, 21→9 … 28→16; FDI 31→8 … 38→1, 41→9 … 48→16. Notebook inverse (cells 117, 129, 132, 141):

```python
def fdi(c):  # c in 1..16, jaw in {'upper','lower'}
    q = (1 if c <= 8 else 2) if jaw == 'upper' else (3 if c <= 8 else 4)
    return q * 10 + ((9 - c) if c <= 8 else (c - 8))
```

| Class | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 | 14 | 15 | 16 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Upper | 18 | 17 | 16 | 15 | 14 | 13 | 12 | 11 | 21 | 22 | 23 | 24 | 25 | 26 | 27 | 28 |
| Lower | 38 | 37 | 36 | 35 | 34 | 33 | 32 | 31 | 41 | 42 | 43 | 44 | 45 | 46 | 47 | 48 |

Class 0 = gum. The two are consistent. Note: upstream `_teeth_labels` names (`l_central_incisor` for 1, etc.) and the dict names `_teeth_codes_lower/_upper` are mislabelled; **do not use them**. The app's FdiNumbering is the `fdi()` function above plus its inverse, with a unit test over all 32 values.

## 5. Reuse map

| Notebook / upstream piece | Reuse | Adaptation |
|---|---|---|
| `DilatedToothSegmentationNetwork`, `models/layer.py` | Vendored verbatim at pinned commit | None |
| `PreTransform`, `process_mesh` | Vendored verbatim | None |
| Checkpoint load `LitDilatedToothSegmentationNetwork.load_from_checkpoint` | Option A [R default]: reuse as-is (needs `lightning`, `torchmetrics`). Option B: load `state_dict`, strip `model.` prefix into the bare network (drops two packages). Either must pass the parity test | Choose in Phase 1 |
| `probs()` | Direct | Wrapped as `DilatedToothSegNet.segment()`, B = 1, seeding added |
| `simplify16k`, `rot24`, `rax`, orientation search, `remove_base`, `postprocess`, `smooth_probs`, `smooth_labels`, `split_pair` | Direct (copied into functions, logic unchanged) | Globals (`JAW`, `NC`, `dev`) become arguments; `print` → structured log |
| `fdi`, `tooth_mesh`, `export_tooth` | Direct | Arguments instead of globals |
| Per-tooth table | Direct | Returns dicts, not pandas |
| Plotly figure, `input()`, Drive paths, Colab cells, training cells, `DropToothAug`, `DriveSync`, `LRStep`, data split cells, report cell 114 | Not used in the app | Training/eval stay in the notebook |
| Evaluation (confusion matrix, Dice, whole-tooth errors, cells 143, 149) | Reused in `ai_engine/scripts/evaluate.py` for offline evaluation only, when ground truth exists | Never called during normal inference |

## 6. Runtime requirements

- [F] Notebook: Python 3 (Colab), torch with CUDA, T4 GPU, `lightning torchmetrics trimesh pyfqmr scipy scikit-learn pandas plotly`. Upstream pins: torch 2.1.0+cu121, lightning 2.1.0, trimesh 4.0.10, pyfqmr 0.2.0, numpy 1.24.4.
- [R] Worker image: Python 3.10, torch 2.1.x (CPU or CUDA 12.1 build), lightning 2.1.x, torchmetrics, trimesh 4.0.x, pyfqmr 0.2.0, numpy 1.24.x, scipy, open3d (ray casting for analysis). Pin versions in Phase 1 after the parity test passes; do not upgrade torch/trimesh/pyfqmr without re-running it.
- [F] Measured 2026-12-09 on a 4-core CPU (torch 2.15, fp32): one forward pass on 16,000 faces takes ~45 s (FPS fallback ~14 s, edge convolutions most of the rest), repeatable to the bit with the seed. A full orientation search is therefore ~45–50 min per scan on CPU. GPU not yet measured.
- [A] Cost per scan: ~61 forward passes (48 + 12 + 1). On a T4 I expect seconds to tens of seconds; on CPU likely several minutes. [M] Not measured; Phase 1 measures it on your hardware. If CPU is too slow, options (for your decision, not silent): run on GPU; or allow `FORCE` orientation when the scan is already in a standard frame.

## 7. Original-mesh correspondence

- All per-face arrays (labels raw/clean, confidence, excluded mask) are indexed by the **original mesh after `merge_vertices()`**. `merge_vertices` does not reorder faces; it may merge vertices. Exports use the same `V, F`.
- [R] Store `original_face_count` and a SHA-256 of `F` bytes in the job result; every later step checks them before using the label array.
- Simplified mesh and orientation matrix are intermediate only (stored for debugging, not used for measurement).
- All measurements (gum line, margin, contacts, insertion axis, undercut) are computed on the **original** mesh in **scanner coordinates (mm)**.

- 2026-12-15: transfer is by closest simplified triangle, excluded faces are tracked by index and set to gum,
  and boundaries are refined on the original mesh: see SEGMENTATION_TRANSFER.md.

## 8. Ground truth

- Normal inference never reads labels; `process_mesh` is given zeros, as in the notebook.
- If an uploaded scan has a Teeth3DS label JSON, the user may attach it; an **evaluation** job then computes Dice/IoU against it (cells 149/150 logic, `fdi_to_label` mapping), shown separately as "evaluation", never mixed into the analysis.

## 9. Storage of pipeline outputs (MinIO, see ARCHITECTURE §6)

```
cases/{case_id}/scans/{scan_id}/original.{stl|ply|obj}
cases/{case_id}/scans/{scan_id}/metadata.json
jobs/{job_id}/seg/labels_raw.u8        # uint8 per original face
jobs/{job_id}/seg/labels.u8            # after recorded clean-up (+ boundary refinement, 2026-12-15)
jobs/{job_id}/seg/labels_clean.u8      # clean-up without refinement          (2026-12-15)
jobs/{job_id}/seg/labels_baseline.u8   # historical nearest-centroid transfer (2026-12-15)
jobs/{job_id}/seg/probs16.f16          # simplified-mesh probabilities n16 x 17 (2026-12-15)
jobs/{job_id}/seg/transfer_src.i32     # source simplified triangle per original face (2026-12-15)
jobs/{job_id}/seg/transfer_dist.f32    # closest-point distance, native units (2026-12-15)
jobs/{job_id}/seg/margin.f16           # top-1 minus top-2 probability (2026-12-15)
jobs/{job_id}/seg/confidence.f16       # float16 per original face
jobs/{job_id}/seg/excluded.bitmask     # faces removed by base removal
jobs/{job_id}/seg/summary.json         # model_version, seed, M, flags, per-tooth table
jobs/{job_id}/seg/preview.glb          # decimated coloured mesh for fast first paint (optional)
jobs/{job_id}/teeth/{fdi}.stl
jobs/{job_id}/result.json              # analysis jobs: gumline, margin, contacts, insertion, undercut, report
```

## 10. Parity test (gate for Phase 1)

1. Run the corrected notebook cell (epoch 35) on 3 scans, save `lab16`, `conf16`, `fl`, `M`, with `torch.manual_seed(0)` before each forward pass.
2. Run `ai_engine` on the same files, same device, same seed.
3. Pass if: `M` identical; `lab16` identical; `fl` identical; per-tooth table identical. If identical is impossible on GPU fp16, the threshold must be agreed with you (proposed ≥ 99.9 % identical faces), not chosen silently.
4. Also re-run the epoch 35 test-set evaluation once (if you can provide the processed test split) and reproduce cell 149's numbers.

## 11. Parity result (2026-12-10)

Scan 1 lower (`/mnt/project-files/1/lower.stl`, 170,798 faces), epoch 35 checkpoint, CPU, seed 0: the corrected notebook cell 141 (`scripts/notebook_reference_epoch35.py`, Lightning loading) and the app pipeline (`dental_ai`, state-dict loading) give **identical** results: orientation matrix (candidate raw-3, confidence 0.964, one fine-tuning step), raw and cleaned 16k labels, 16k confidences, original-mesh labels and confidences (`docs/parity_scan1_lower.txt`). 14 teeth (31–37, 41–47), no base removal, 61 model passes. With both runs sharing the 4-core CPU each took about 100 minutes; alone it is about 45 minutes. GPU parity is not measured (no GPU here); if fp16 on GPU is not bit-identical, the threshold needs your agreement (§10).
