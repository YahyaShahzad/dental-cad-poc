# Measurement validation (Phase 5)

Date: 2026-12-14. Algorithm `dental_ai.anatomical_dimensions/1.0.0`, unchanged. Legend: [F] fact, [A] assumption, [M] missing.

## Scope and conclusions

| Question | Result |
|---|---|
| Mathematical correctness (does the code compute its definitions exactly?) | **Established on synthetic solids.** Error against the polygonal reference ≤ 1e-12 % for all four metrics under rigid motion, scaling, resolution change and fragmentation. |
| Surface-area discretisation (mesh vs true surface) | Quantified: polygon area underestimates curved surfaces by 1.9 % (n = 16 segments) to 0.0075 % (n = 256). This is a property of the scan mesh, not of the algorithm. |
| Robustness to vertex noise | Bounded: widths/height ≤ 0.98 % (abs ≤ 0.06 units at σ = 0.02), area ≤ 1.2 %. Extremes-based widths are biased upward by noise. |
| Effect of segmentation choices on saved scans | Reported as **discrepancies** (no ground truth), see below. |
| Anatomical accuracy | **Not established.** [M] No physical reference measurements (calipers, CBCT, labelled reference scans) are available. |
| Clinical accuracy | **Not established.** Research prototype. |
| Physical units | Saved scans are **unconfirmed**; all saved-case values are in native scan units and are not assumed to be millimetres. |

## Synthetic method

`ai_engine/scripts/validate_dimensions.py` builds arches with an explicit frame [F]:

- Arch plane z = 0, occlusal direction +z. Target FDI 36 at the origin; mesial neighbour 35 at +x, distal 37 at −x; opposite-side teeth 45, 47 at y = 16. So mesiodistal = x, buccolingual = y, crown axis = z.
- All five teeth are the same solid, so tooth centroids are coplanar and the frame is exact.
- Each solid stands on z = 0 with its bottom disc labelled gum: the cervical reference is the ring at z = 0.
- Solids: box 6 × 4 × 5; cylinder r = 3, h = 5; cylinder r = 3, h = 3 with a hemispherical cap (crown-like curved surface).

References:

- `analytic_true`: continuous solid (cylinder area 2πrh + πr², domed area 2πrh + 2πr²; box exact).
- `mesh_exact`: the same polygonal surface the algorithm receives, from closed-form trapezoid and fan formulas, independent of the code under test. Ring vertices start at angle 0 with n divisible by 4, so polygon x and y extents equal the diameter.

Scenarios: baseline; 3 random rigid transforms (rotation + translation up to ±100); uniform scale s ∈ {0.1, 2, 25} (expected lengths × s, area × s²); resolution (box subdivided 1–2×, curved solids n = 16…256); Gaussian vertex noise σ ∈ {0.005, 0.02} (seeded); a detached unit cube labelled as the target 2 units above the crown (expected full region: height 8, area 130; largest component unchanged).

## Synthetic results (largest component; full table in `validation/dimension_synthetic_summary.csv`)

| Group | Reference | Mesiodistal MAE / RMSE | Buccolingual MAE / RMSE | Crown height MAE / RMSE | Area MAE / RMSE (max %) |
|---|---|---|---|---|---|
| Baseline | mesh_exact | 0 / 0 | 0 / 0 | 0 / 0 | 4.7e-15 / 8.2e-15 (1e-14 %) |
| Baseline | analytic_true | 0 / 0 | 0 / 0 | 0 / 0 | 0.073 / 0.092 (0.12 %) |
| Rigid transform | mesh_exact | 5.7e-15 / 6.1e-15 | 1.1e-14 / 1.2e-14 | 5.1e-15 / 6.5e-15 | 7.0e-14 / 8.0e-14 (1e-13 %) |
| Uniform scale | mesh_exact | 0 / 0 | 1.2e-17 / 3.7e-17 | 3.2e-15 / 9.5e-15 | 6.4e-15 / 1.9e-14 (2e-14 %) |
| Resolution | mesh_exact | 0 / 0 | 9.8e-16 / 2.0e-15 | 3.6e-16 / 6.9e-16 | 7.1e-15 / 1.2e-14 (2e-14 %) |
| Resolution | analytic_true | 0 / 0 | 9.8e-16 / 2.0e-15 | 3.6e-16 / 6.9e-16 | 0.443 / 0.827 (1.91 %) |
| Vertex noise | mesh_exact | 0.023 / 0.031 (0.92 %) | 0.032 / 0.038 (0.98 %) | 0.014 / 0.021 (0.71 %) | 0.319 / 0.582 (1.19 %) |
| Fragmentation | mesh_exact | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |

Units are native synthetic units (area: units²). Fragmentation full region: height 8 and area 130 as expected, i.e. the full-region scope includes detached fragments by definition. Declared unit evidence scales lengths by k and area by k²; unconfirmed evidence keeps `native_unit` (tested).

[F] No reproducible mathematical error was found, so no algorithm change is proposed.

[A] Limits of the synthetic check: the frame comes from ideal coplanar neighbours; real arches have curved, tilted neighbours and the axes are then estimates (`*_axis` status `estimated`). Width is an extreme-point extent along an axis, so it is sensitive to outlier vertices and noise. Crown height uses the median of the labelled tooth–gum boundary, so it depends on where the segmentation places that boundary.

## Saved segmentations: discrepancies, not errors

`backend/app/scripts/validate_saved_dimensions.py` (read-only; integrity-checked loader; no inference) measured the saved raw and clean labels of cases 1001–1003, tooth 36, unconfirmed units. Full rows: `validation/dimension_saved_discrepancies.csv`.

| Case | Comparison | Mesiodistal | Buccolingual | Crown height | Area |
|---|---|---|---|---|---|
| 1001 | full region vs largest component (clean) | 12.73 vs 10.23 (19.6 %) | 11.48 vs 9.04 (21.3 %) | unavailable (no cervical reference) | 206.9 vs 69.0 (66.7 %) |
| 1001 | raw vs clean (full region) | 0.018 % | 0.009 % | unavailable | 0.56 % |
| 1002 / 1003 | full region vs largest component | 0 % (1 component) | 0 % | 0 % | 0 % |
| 1002 / 1003 | raw vs clean (either scope) | 12.020 vs 12.022 (0.013 %) | 0.044 % | 4.791 vs 4.804 (0.26 %) | 0 % |

Values in native scan units (area in native units²). Case 1001's target label has 385 connected components; its largest component holds about one third of the labelled area, so the full-region and largest-component values describe different surfaces and neither is known to be correct. Cases 1002 and 1003 give identical values and are treated as one scan, not two independent samples [A]. In 1002/1003 the clean-up left the tooth faces unchanged (area identical) but changed neighbouring labels, which moved the estimated frame and the cervical boundary slightly.

## Reproduce

```bash
# Synthetic (offline throwaway container)
docker run --rm --network none -v "<project>/ai_engine:/srv/ai_engine:ro" -v "<project>/docs/validation:/out" \
  -w /srv dental-cad-poc-worker:latest python ai_engine/scripts/validate_dimensions.py /out
# Tests
... python -m pytest -q tests/test_dimension_accuracy.py   # in /srv/ai_engine, pytest from samples/.phase4/deps
# Saved cases (running local-dev worker, read-only)
docker exec -w /srv/backend dental-cad-local-dev-worker-1 python -m app.scripts.validate_saved_dimensions 1001 1002 1003
```

## What would establish anatomical accuracy

Physical reference measurements of the same teeth (digital caliper on the cast or tooth, or a reference scan with labelled landmarks) together with a verified scale for the scan units. Then report MAE, RMSE and percentage error per metric against those references, separately from the synthetic results above.
