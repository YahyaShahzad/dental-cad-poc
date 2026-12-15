# Anatomical dimensions API

These lab-authenticated endpoints use the existing case and job scopes. The isolated development base URL is `http://127.0.0.1:15173/api/v1`.

| Endpoint | Behavior |
| --- | --- |
| `POST /cases/{case_id}/target` | The default confirmed target request includes dimensions in the analysis chain. When segmentation is queued or running, the dimensions request is deferred until that scan is segmented. |
| `POST /cases/{case_id}/analysis` | Request the default chain or pass `modules: ["dimensions"]` to recalculate dimensions and refresh report facts. Returns the existing `202` job list. An unfinished segmentation for the selected jaw returns `409`. |
| `GET /cases/{case_id}/analysis` | The usual analysis map includes a `dimensions` entry. |
| `GET /cases/{case_id}/analysis/dimensions` | Returns the current `{job, result}` or JSON `null` if no request matches the current target and segmentation. Pending requests have a null result. A geometry rejection has a failed job and an unavailable result with a reason. |
| `GET /jobs/{job_id}/result` | Retrieves a completed job by ID, including historical dimension results with their original input identifiers and unit evidence. |

## Recalculate

```json
{
  "modules": ["dimensions"],
  "options": {
    "labels": "raw",
    "unit_evidence": {
      "status": "declared",
      "millimetres_per_native_unit": 1.0,
      "source": "Scanner export declaration"
    }
  }
}
```

The first request for a scan defaults to clean labels and unconfirmed units. Omitting an option keeps that scan's most recent setting. Pass `{"status":"unconfirmed"}` to clear a declared or verified scale. Both `declared` and `verified` require a positive scale and an evidence source. `verified` records evidence supplied by the caller. The backend does not perform physical calibration. A successful replacement segmentation reruns dimensions and refreshes the report for the current tooth when it has a prior request on that scan.

## Result example

Selected fields from a current-result response:

```json
{
  "job": {"job_id": "…", "type": "dimensions", "status": "succeeded", "scan_id": "…"},
  "result": {
    "status": "low_confidence",
    "processing_time_ms": 1196.551,
    "inputs": {
      "case_id": "…", "scan_id": "…", "segmentation_run_id": "…",
      "target_fdi": 36, "label_variant": "clean",
      "algorithm_version": "dental_ai.anatomical_dimensions/1.0.0",
      "units": {"status": "unconfirmed", "millimetres_per_native_unit": null, "source": null}
    },
    "values": {
      "coordinate_space": "original_scan_native",
      "regions": {
        "full_region": {
          "mesiodistal_width": {
            "metric": "mesiodistal_width", "value": 12.73, "unit": "native_unit",
            "quality_status": "low_confidence",
            "warning_reason": "The target label has 385 edge-connected components."
          },
          "visible_crown_height": {
            "metric": "visible_crown_height", "value": null, "unit": "native_unit",
            "quality_status": "unavailable",
            "warning_reason": "A signed crown axis and a usable cervical gum boundary are required."
          }
        }
      },
      "component_comparison": {
        "relative_difference_threshold": 0.05,
        "significant_metrics": ["mesiodistal_width", "buccolingual_width", "tooth_surface_area"]
      }
    }
  }
}
```

Both `full_region` and `largest_component` contain widths, visible crown height, area, centroid, three anatomical axes, and component count. `components` lists surface area, area fraction, face count and native centroid per component. Direction vectors, endpoints and native support points use the original scan coordinate system. Use the returned metric unit for display. Width, height, and area differences at or above 5% of the full-region value are flagged. Unavailable measurements use JSON `null`.

## Integrity and persistence

Requests pin the case, scan, FDI, segmentation job, label variant, unit evidence and algorithm version. Superseded work is cancelled before publishing results. The worker verifies the original mesh face count and face-order hash, and the label count and encoding. New segmentation runs record hashes of the original file and each label artifact. For saved runs that predate those hashes, the worker checks the original triangles against the stored viewer STL in face order at STL precision and checks clean label counts against the summary. Historical raw artifacts have no individual label digest.

PostgreSQL records the dimensions job. Local MinIO stores its parameters and result JSON. The existing report includes separate structured facts for each scope, with each metric's value, unit, status and reason. The existing `size_mm` field remains in segmentation summaries.
