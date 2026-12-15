"""Recover missing per-tooth STL artifacts of succeeded segmentations from saved data (no inference).

Saved development segmentations were copied into the local store without `jobs/{job}/teeth/{fdi}.stl`.
This rebuilds them exactly as the pipeline does (`dental_ai.extraction.tooth_mesh` on the original scan and the
saved clean labels), after the dimensions worker's integrity checks (face-order hash, legacy mesh or recorded
checksums, per-class face counts). Existing files are never overwritten. Each STL is checked before upload:
face count equals the summary, every vertex is an original scan vertex, faces map to the labelled faces.

Usage: python -m app.scripts.recover_tooth_stls [--apply]     (default: dry run)
"""
import io
import sys

import numpy as np
import trimesh

from dental_ai.analysis import dimensions
from dental_ai.extraction import tooth_mesh
from dental_ai.fdi import fdi_to_class

from ..db.session import session_factory
from ..domain.models import Job
from ..gateways.storage import get_storage, seg_key, tooth_key
from ..schemas.dimensions import DimensionInputs
from ..services import job_queue
from ..pipeline.dimensions_worker import _load_arch


def recover(apply: bool) -> int:
    st, problems = get_storage(), 0
    with session_factory()() as db:
        jobs = db.query(Job).filter(Job.type == "segmentation", Job.status == "succeeded").all()
        for seg in jobs:
            fdis = sorted(r.fdi for r in seg.regions)
            missing = [f for f in fdis if not st.exists(tooth_key(seg.job_id, f))]
            if not missing:
                continue
            scan_id = job_queue.params(seg).get("scan_id")
            scan = next(s for s in seg.case.scans if str(s.scan_id) == scan_id)
            selected = DimensionInputs(case_id=str(seg.case_id), scan_id=str(scan.scan_id), target_fdi=fdis[0],
                                       segmentation_run_id=str(seg.job_id), label_variant="clean",
                                       algorithm_version=dimensions.ALGORITHM_VERSION, units={"status": "unconfirmed"})
            arch = _load_arch(scan, seg, selected)  # raises on any integrity mismatch
            summary = st.get_json(seg_key(seg.job_id, "summary.json"))
            counts = {t["fdi"]: t["face_count"] for t in summary["teeth"]}
            vertex_set = {tuple(v) for v in np.asarray(arch.V)}
            for fdi in missing:
                cls = fdi_to_class(fdi, scan.jaw)
                mesh = tooth_mesh(arch.V, arch.F, arch.labels, cls)
                ok = (len(mesh.faces) == counts.get(fdi) == int((arch.labels == cls).sum())
                      and all(tuple(v) in vertex_set for v in np.asarray(mesh.vertices)))
                data = mesh.export(file_type="stl")
                back = trimesh.load(io.BytesIO(data), file_type="stl", process=False)
                ok = ok and len(back.faces) == len(mesh.faces) and np.allclose(back.triangles, mesh.triangles, atol=1e-4)
                problems += not ok
                action = "write" if apply and ok else "would write" if ok else "REFUSED"
                print(f"case {seg.case.case_number} {scan.jaw} job {str(seg.job_id)[:13]} FDI {fdi}: "
                      f"{len(mesh.faces)} faces, {len(data)} bytes, {action}")
                if apply and ok:
                    st.put(tooth_key(seg.job_id, fdi), data, "model/stl")
    return problems


if __name__ == "__main__":
    sys.exit(1 if recover("--apply" in sys.argv) else 0)
