# Segmentation transfer, face identity and boundary refinement (Phases 2–3)

Status: implemented 2026-12-15 on branch `claude/project-thread-oynjq5`, **not committed** until the person has
reviewed it on the PC. Approved by the person (thread "Improve segmentation transfer and tooth measurements",
2026-12-15): boundary refinement on by default with raw labels kept; `BoundaryRefiner` and `MeasurementQuality`
added to ARCHITECTURE §8. Audit that motivated it: `docs/PHASE1_AUDIT.md`.

Legend: **[F]** fact (code or measured), **[A]** assumption / tunable, **[M]** missing.

The model, checkpoint, 17 classes, FDI mapping, orientation search and the 16k simplification are unchanged.
The original mesh (after `merge_vertices`) and its face order are unchanged. Nothing here edits geometry.

---

## 1. Data flow

```
original V,F ──remove_base_tracked──▶ Vi,Fi + kept[i] (original index of input face i, -1 = hole-repair face)
                                       │
                                       ▼ simplify16k → V16,F16 → model (unchanged) → P16 (n16 × 17)
                                                                  lab16 raw / postprocess → lab16 clean
original face centroids C ─────────────┤
   baseline:  nearest 16k centroid ─────▶ labels_baseline (historical, parity)
   new:       closest 16k triangle ─────▶ src, dist, P = P16[src], margin, labels_raw, labels_clean(pre)
                                       ▼
                     BoundaryRefiner (original mesh graph cut) ─▶ refined
                                       ▼
                     smooth (off) → MIN_FACES → swap (off)  → labels (final), labels_clean (no refinement)
excluded faces (not in kept) are class 0 in labels_raw, labels_clean and labels; src = -1, dist = NaN.
```

## 2. Original-face identity through base removal  (`preprocess.remove_base_tracked`)

Old behaviour [F]: after base removal, `excluded` was rebuilt by matching original face centroids against the
base-removed mesh (`d > 1e-6`) and was **never applied to the labels**, so removed base faces and dropped loose
parts still received the label of their nearest 16k face.

New behaviour:
1. The flat-face mask and `update_faces` keep the face order, so the surviving original ids are
   `flatnonzero(~mask)`.
2. The largest component is chosen with exactly the same trimesh calls as before (`split(only_watertight=False)`),
   so the model input is **bit-identical** (tested against a verbatim copy of the old function). The index of the
   chosen part is mapped to `trimesh.graph.connected_components(...)`, the same call `split` makes internally.
3. The map is **verified**: the first `len(component)` output triangles must equal the original triangles at the
   mapped ids, coordinate for coordinate; otherwise the run fails loudly. Faces added by trimesh's small-hole repair
   get id `-1` and are counted in `faces_added_by_hole_repair`.
4. `info.faces_removed` is now the number of original faces actually removed (it used to be
   `len(F) - len(output faces)`, which hole-repair faces made too small).

## 3. Closest-triangle transfer  (`transfer.py`, class PredictionTransfer)

For every original face centroid `c`, the exact closest point on the simplified surface:
- Exact point–triangle distance: Ericson, *Real-Time Collision Detection* §5.1.5, vectorised; degenerate triangles
  handled.
- Candidate search with a certificate: every simplified triangle is covered by barycentric grid samples no farther
  than `h` from any of its surface points (`h ≤ median edge / 4`). The triangles owning the k nearest samples are
  tested exactly; the result is accepted only if `best ≤ d_k − h` (no other triangle can be closer). Otherwise k is
  multiplied by 4. Tested equal to brute force to 1e-12.
- Stored per original face: `transfer_src` (simplified triangle id), `transfer_dist` (native units), the full
  17-class probability `P16[src]` (rebuilt on demand from `probs16.f16`; not stored per original face to save
  ~10 MB per scan), `margin` = top-1 − top-2 probability.
- `confidence.f16` keeps its meaning (max model probability of the source triangle) so existing thresholds are not
  silently changed; it is 0 for excluded faces.

Measured on sample scans (fast CPU mode, forced orientation, 2026-12-15) [F]:

| scan | faces | transfer time | same source triangle as nearest centroid | distance p50 / p99 / max (native) |
|---|---|---|---|---|
| 1 lower | 170,798 | ~5 s | 67 % | 0.005 / 0.024 / 0.059 |
| 3 upper | 265,473 | ~9 s [A, before spacing tuning: 28 s] | 65 % | 0.008 / 0.036 / 0.289 |

## 4. Boundary refinement  (`refine.py`, class BoundaryRefiner, inside LabelPostprocessor)

Problem [F]: labels on the original mesh change only where the 16k triangles change, so boundaries are
piecewise-straight at the 16k resolution and can sit a fraction of a simplified triangle away from the
anatomical groove.

Energy (Potts Markov random field on the original face-adjacency graph):

    E(L) = Σ_i a_i · −log P_i(L_i)  +  λ Σ_(i,j) w_ij · [L_i ≠ L_j]
    a_i  = area_i / mean area
    w_ij = (ℓ_ij / mean ℓ) · exp(−θ_ij / σ),   σ = 0.35 rad on concave edges, 1.5 rad on convex edges

θ is the dihedral angle. Concave edges (interproximal valleys, gingival crease) make a cut cheap; convex edges
(cusp ridges, marginal ridges) keep most of their cost; flat surface costs the full edge length. This is not a
majority vote: a face changes only if the model's own probability for the new label, weighed against the
geometry, lowers the total energy.

Solver: α–β swap graph cuts (Boykov, Veksler & Zabih, 2001), exact for each move, using
`scipy.sparse.csgraph.maximum_flow` (no new dependency); 2 sweeps over the label pairs that touch.

Restrictions (brief §3) and guards:
- Only faces within `1.5 × median simplified edge` of an existing label change may move (the transfer can only be
  wrong on that scale). Units-free: derived from the mesh the model ran on.
- A face may only take a label found on a label-change edge within that radius: no new teeth, no jump across a
  tooth, so neighbouring teeth cannot merge.
- Excluded faces are fixed (asserted).
- Guard 1: any new disconnected piece of a class (including gum) is reverted.
- Guard 2: if a tooth gains or loses more than 15 % of its area, all its changes are reverted.
- Every move (pair, sweep, faces), guard, band size, energy before/after and per-class gains/losses are stored in
  `summary.refinement` and the step `boundary_refinement` is listed in `steps_applied` (UI and report).

Parameters λ = 1, σ, band scale are **[A]**: chosen by reasoning and checked on scan 1 lower; to be tuned when
ground-truth or dentist-annotated boundaries exist (`scripts/evaluate.py`).

### Comparison with the nearest-centroid baseline, scan 1 lower [F]

No ground truth exists for the sample scans [M], so these are geometric proxies, not accuracy:

| labels | boundary length | len-weighted signed concavity at boundary (tooth–gum / tooth–tooth) | extra tooth pieces |
|---|---|---|---|
| baseline (nearest centroid + clean-up) | 772 | 4.7° / 7.4° | 18 |
| closest triangle + clean-up | 647 | 8.5° / 18.7° | 20 |
| + boundary refinement (default) | 543 | 12.4° / 29.2° | 1 |

Scan 2 upper, same method: boundary length 755 → 648 → 506; concavity tooth–gum 4.4° → 8.7° → 13.9°,
tooth–tooth 9.6° → 16.8° → 25.1°; extra tooth pieces 12 → 22 → 0; one guard revert (67 faces); ~1 s.

Shorter boundaries are less jagged; higher concavity means the cut follows valleys (grooves, gingival crease).
Refinement changed 1,301 of 170,798 faces (0.8 %); 3 guard reverts (43 faces); ~1 s.

## 5. Stored artifacts (MinIO, `jobs/{job_id}/seg/`)

| file | content |
|---|---|
| `labels.u8` | final labels: clean-up + refinement (what measurements, gum line, tooth STLs and the viewer use) |
| `labels_raw.u8` | argmax transferred by closest triangle, no clean-up |
| `labels_clean.u8` **new** | clean-up without refinement |
| `labels_baseline.u8` **new** | historical nearest-centroid transfer + clean-up |
| `probs16.f16` **new** | simplified-mesh probabilities (n16 × 17) |
| `transfer_src.i32`, `transfer_dist.f32`, `margin.f16` **new** | per original face |
| `confidence.f16`, `excluded.bitmask` | unchanged meaning (excluded is now index-tracked) |

`summary.json` gains `transfer` (method, distance percentiles, low-margin face count, agreement with the
baseline) and `refinement` (the log). An older Kaggle bundle returns only the four historical arrays; the worker
then stores those (rebuild the bundle with `kaggle/build_bundle.py` to get the new ones remotely).

## 6. Parity

`scripts/segment_scan.py` writes the historical nearest-centroid arrays as `fl` / `conf`, so
`scripts/parity_check.py` compares exactly what it compared before; the new arrays are saved as `fl_app`,
`fl_clean`, `fl_raw`, `conf_app`, `transfer_*`, `margin`. The 16k outputs (`raw16`, `lab16`, `conf16`, `M`) are
untouched by this change.

## 7. Backward compatibility

- `Options(transfer="nearest_centroid", refine=False)` reproduces the old final labels except that excluded faces
  are now gum (tested).
- `remove_base()` keeps its 3-tuple API.
- Old segmentation runs in MinIO keep working (new files are optional for readers).

## 8. Known limitations

- No ground-truth boundary accuracy yet [M]; the comparison above is geometric.
- Refinement uses one probability per source triangle (no interpolation between triangles) [A].
- The band radius scales with the simplified mesh, not with a clinical tolerance [A].
- `confidence` of a face whose label was changed by clean-up or refinement still reports the model's max
  probability, not the probability of the final label (Phase 5 quality work) [F].
