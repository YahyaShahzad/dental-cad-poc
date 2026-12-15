# Phase 1 audit: segmentation transfer, tooth extraction and anatomical measurements

Repository: `fabihamulla/poc_cad`, commit `1394b58` ("Final POC"). Audit date 2026-12-15. No code was changed.

Legend: **[F]** fact read in the code (file:line), **[A]** assumption or judgement, **[M]** missing information.

---

## 1. Current architecture (as built)

```
upload ─▶ io.load_scan (trimesh, merge_vertices, extent plausibility check)
        ─▶ pipeline.run_segmentation
             preprocess.remove_base   (flat end ≥10 % area → drop flat faces, keep largest component)
             preprocess.simplify16k   (pyfqmr → ≤16,000 faces)
             orientation.search       (61 passes, highest mean confidence)
             DilatedToothSegNet.segment → P16 (16k × 17 softmax)
             lab16 = argmax, conf16 = max ; postprocess (largest piece per class on 16k mesh)
             TRANSFER: cKDTree(16k centroids).query(original centroids) → copy label + max-prob
             MIN_FACES<100 on original mesh ; excluded mask (centroid match)
             extraction.tooth_table   (OBB extents per class)
        ─▶ MinIO: labels_raw.u8, labels.u8, confidence.f16, excluded.bitmask, summary.json
        ─▶ dimensions_worker → analysis.dimensions.measure (Fabiha engine) on original mesh
        ─▶ analysis_worker   → gumline, margin (ridge + spline), contacts, insertion, undercut
        ─▶ frontend ViewerEngine + DimensionOverlays (lines, endpoints, axis arrows)
```

Files involved: `ai_engine/dental_ai/{io,preprocess,orientation,segmentation,postprocess,pipeline,extraction,fdi}.py`, `ai_engine/dental_ai/analysis/{common,dimensions,gumline}.py`, `analysis/margin/{__init__,ridge,spline}.py`, `backend/app/worker/{pipeline_worker,dimensions_worker,analysis_worker,remote_segmentation}.py`, `backend/app/services/{dimensions_service,unit_labels}.py`, `backend/app/schemas/dimensions.py`, `kaggle/seg_server.py`, `frontend/src/viewer/{ViewerEngine,DimensionOverlays}.ts`, `frontend/src/workspace/{DimensionsPanel.tsx,dimensions.ts,useDimensions.ts}`.

The model, its checkpoint guard, the 17-class FDI map and the orientation search are sound and are **not** touched by this plan.

---

## 2. Problems found

### 2.1 Label transfer (simplified → original) — `pipeline.py:85-87`

| # | Finding | Type |
|---|---|---|
| T1 | Correspondence is nearest 16k **face centroid** (`cKDTree(V16[F16].mean(1))`), not closest point on the 16k surface. Near boundaries, a large 16k triangle's centroid can be farther than a neighbouring small triangle's, so the wrong tooth or gum wins. | [F] |
| T2 | Only the hard label and the max probability are transferred. The full 17-class `P` is discarded after `argmax`, so no class margin, no second-best class, no boundary uncertainty is available downstream. | [F] |
| T3 | No source triangle id and no transfer distance are stored per original face. | [F] |
| T4 | For the **clean** labels, `confidence` is the max of the *raw* softmax even where `postprocess` changed the label, so confidence can describe a different class than the label it sits next to. | [F] |
| T5 | No boundary refinement on the original mesh; the only option (`smooth_labels`, off by default) is a plain majority vote. | [F] |

### 2.2 Base removal and face identity — `preprocess.py:7-30`, `pipeline.py:98-102`

| # | Finding | Type |
|---|---|---|
| B1 | **Excluded faces still receive tooth labels.** The excluded mask is computed *after* transfer and is never applied to `labels`/`labels_raw`. Every original face, including the removed base and dropped small parts, gets the label of its nearest 16k face. Measurements, gum line, extraction and the tooth table do not read `excluded`; only the viewer greys them. | [F] |
| B2 | The kept/removed split is rebuilt by matching centroids (`d > 1e-6`) instead of tracking indices. Duplicate or coincident faces, or float drift, can mark a removed face as kept (or the reverse). | [F] |
| B3 | `remove_base` docstring says it "returns the indices of the kept faces"; it does not. | [F] |
| B4 | No regression tests for base removal, reindexing or the excluded mask. | [F] |

### 2.3 Tooth extraction — `extraction.py`, `analysis/common.py:quality`

| # | Finding | Type |
|---|---|---|
| E1 | `tooth_table` reports oriented-bounding-box extents as `size_mm` (PCA box, native units, not anatomical). | [F] |
| E2 | No connected-component analysis at extraction; fragments under 2 % of a tooth's faces are silently ignored by `quality()`. | [F] |
| E3 | No detection of missing teeth (FDI gaps), incomplete crowns, or a neighbour tooth's surface wrongly included. | [F] |
| E4 | `MIN_FACES = 100` counts **original** faces; on a 300k-face scan this is a tiny area, so the threshold depends on scan resolution. | [F]/[A] |

### 2.4 Measurement engine (Fabiha) — `analysis/dimensions.py`

The engine is careful and largely correct (area-weighted centroid, valid-face filter, area × scale², full-region vs largest-component scopes, provenance fields). Issues:

| # | Finding | Type |
|---|---|---|
| D1 | **Why everything shows "Low confidence".** `metric()` sets `low_confidence` whenever *any* warning is present, and `units_unconfirmed` is added to every physical metric. With unconfirmed units (the default), every length and area is low confidence regardless of geometry. Quality is one generic flag, not separate segmentation / mesh / anatomy / unit assessments. | [F] |
| D2 | Mesiodistal axis uses only the two immediate neighbours; with one missing it falls back to the tooth's own centroid, giving a one-sided, short tangent. No multi-tooth arch curve fit, no outlier check of neighbour centroids. | [F] |
| D3 | Occlusogingival axis is the **arch-plane normal** for every tooth; the tooth's own long axis/tilt is not used. Fine for incisors on a flat arch, biased for tipped molars. | [F]/[A] |
| D4 | Orthogonality, normalisation and handedness are true by construction but never checked or recorded. | [F] |
| D5 | `_width` takes the extreme vertices along the axis over the whole region; one mislabelled vertex at the rim (neighbour spill-over) sets the width. No outlier/robust check. | [F] |
| D6 | `_height` ("visible crown height") = highest vertex minus length-weighted median cervical-boundary offset. It is not a bbox difference, but it is the only OG definition. **Prepared axial-wall height and preparation-margin length do not exist** in this engine; the margin module (`margin/`) is separate and not linked. | [F] |
| D7 | Cervical reference = label boundary with gum. That is an AI label edge, not a verified CEJ or finish line (the code already says so for the gum line). | [F] |
| D8 | Segmentation confidence check is a single mean ≥ 0.80 threshold. | [F] |

### 2.5 Units — `io.py`, `dimensions.UnitEvidence`, `services/unit_labels.py`

| # | Finding | Type |
|---|---|---|
| U1 | `UnitEvidence` correctly rejects invalid scales and keeps declared vs verified apart; areas use scale². | [F] |
| U2 | `io.load_scan` names fields `extents_mm`, `surface_area_mm2` without evidence, and the upload rejects scans whose size is not mm-plausible. | [F] |
| U3 | No scanner metadata is read (PLY header comments/elements, OBJ comments, STL 80-byte header text). | [F] |
| U4 | Legacy modules (gum line, margin, contacts…) store `*_mm` fields in native units; `unit_labels` relabels them only for display. | [F] |

### 2.6 Viewer — `frontend/src/viewer`

| # | Finding | Type |
|---|---|---|
| V1 | MD/BL/OG lines, endpoints and axis arrows are drawn. Excluded faces are greyed. | [F] |
| V2 | No overlay for uncertain faces, the tooth segmentation boundary, adjacent teeth or the preparation margin in the dimensions view; no "select a measurement → highlight its line, endpoints, axis, warnings, underlying faces" interaction. | [F] |

### 2.7 Tests

33 `ai_engine` tests cover the dimensions engine on synthetic boxes and saved fixtures. There are **no** tests for transfer, base removal, excluded handling, extraction fragments or FDI gaps. Baseline run of the existing dimension tests in this container: see §5.

---

## 3. Constraints that shape the plan (from CLAUDE.md / docs)

- Model, checkpoint, 17 classes, FDI map, B = 1, seeding: unchanged. `parity_check.py` compares 16k outputs and (when no base removal) original-mesh labels from the **nearest-centroid** transfer. The new transfer must therefore be stored *next to* the baseline, and parity keeps checking the baseline arrays. [F]
- Refinement is a prediction-changing step: raw labels kept, every step recorded, shown in UI and report. [F]
- New classes only as in ARCHITECTURE §8: `PredictionTransfer` and `ToothExtractor` are already listed; a `BoundaryRefiner` (inside `LabelPostprocessor`) and a `MeasurementQuality` helper need your approval as §8 additions. [F]
- Large arrays go to MinIO, not DB rows; no new migration is expected. [A]

---

## 4. Plan for Phases 2–8

**Phase 2 — correctness (transfer + identity).**
- `remove_base` returns `kept_face_ids` (index tracking through face mask and component split); `excluded` built from ids, not centroids.
- New `transfer.py` (`PredictionTransfer`): closest point on 16k triangles (trimesh `closest_point` / BVH), storing per original face: source triangle id, distance, barycentric-interpolated probabilities over the 3 vertex-ring faces of the hit triangle (or the hit face's P when on an interior), top-1, top-2, margin.
- Excluded faces forced to class 0 with probability flag `excluded`, in raw, clean and refined arrays.
- Artifacts: `probs16.f16` (16k × 17, ~0.5 MB), `transfer_src.u32`, `transfer_dist.f32`, `margin.f16`; per-face 17-class probs rebuilt on demand rather than stored (~10 MB/scan otherwise).
- Baseline arrays (`labels*.u8` from nearest centroid) stay for parity and comparison; summary records `transfer_method`.
- Tests: synthetic two-tooth meshes with known boundary, base slab removal, reindexing, duplicated faces.

**Phase 3 — boundary refinement.**
- Graph cut / α-expansion-style energy on the original face graph, limited to an uncertain band (low margin or near a label change): unary = −log P (transferred), pairwise = edge-length × exp(−dihedral/σ) with curvature (concave edges cheap to cut, so cuts follow interproximal grooves and the gingival crease). Only labels already present within the band may be chosen (no new teeth, no merging across a tooth that is not adjacent). Implemented with scipy (no new dependency) via iterated conditional modes or a small max-flow per label pair. [A: solver choice to confirm in code]
- Guards: per-tooth face count change cap, connectivity check, narrow structures kept (no erosion).
- Store `labels_refined.u8` + an operations log. Evaluate against the nearest-centroid baseline on the 8 sample scans (agreement, boundary length/jaggedness, fragment count) and on Teeth3DS ground truth through `scripts/evaluate.py` only.

**Phase 4 — measurements (extend Fabiha's engine in place, same functions).**
- Arch tangent from a smooth curve through all valid tooth centroids (outlier rejection), neighbour-based when available.
- OG axis: arch normal blended with the tooth's cervical-loop plane normal; recorded source.
- Robust widths (trimmed percentile extremes with reported actual endpoints), keep current definitions as named, add new ones under new names — no silent redefinition.
- New metrics: `prepared_axial_wall_height`, `preparation_margin_length` (using `margin/` output, unavailable unless a margin exists; never the gum line presented as finish line).
- Explicit orthogonality / unit-length / handedness checks recorded.

**Phase 5 — quality system + units.**
- Separate `segmentation_quality`, `mesh_quality`, `anatomical_quality`, `unit_quality` blocks with raw numbers; state per metric ∈ {high, medium, low, unavailable, requires_dentist_review} with each cause listed.
- Unconfirmed units no longer downgrade geometric confidence; they make the unit display "native units", not mm.
- Stability: re-measure under small perturbations (boundary ±1 face ring, axis ±2°, sub-sampling) and report spread; method recorded.
- Scanner metadata read from PLY/OBJ/STL headers as *declared* evidence only.

**Phase 6 — viewer.** Uncertain-face overlay, tooth boundary, margin, adjacent teeth; click a measurement → highlight line, endpoints, axis, value + unit, status, warnings, and the faces it was measured on. No dashboard redesign.

**Phase 7 — tests.** Synthetic meshes with known answers for every item in brief §10; regression on saved fixtures; parity check on the sample scans (needs the checkpoint, available in project files).

**Phase 8 — final report** with files, algorithms, bugs fixed, tests passed/failed, limitations, performance.

**Clinical validation (brief §11):** I can add the tooling (MAE, RMSE, ICC(2,1), Bland–Altman, repeatability, per definition) to `scripts/validate_dimensions.py`. Results need dentist reference measurements, which the project does not have yet [M].

---

## 5. Baseline

- Existing tests, run 2026-12-15 in a clean Python env: `test_dimensions.py`, `test_dimension_accuracy.py`, `test_analysis.py` → 30 passed, 1 skipped (saved-segmentation fixtures not present), 8.6 min. Torch-dependent tests were not run here.
- Performance today: ~11.5 s per forward pass fast CPU, 61 passes; transfer + measurement are seconds. Closest-point transfer on ~300k faces is expected to add a few seconds; refinement on a band should stay under ~10 s per scan [A, to measure].
