"""Export requests (API side). The bundle itself is built by the worker task `export.run`.

`export_file` hangs off a `design` (ERD). When a case has no design yet (margin not run), the worker creates
design version 1 with no margin so the export can be recorded."""
import uuid

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..domain.models import Case, ExportFile, Job, User
from ..gateways.storage import get_storage
from . import job_queue


def request(db: Session, user: User, case: Case, items: list[str]) -> Job:
    return job_queue.create(db, case.case_id, "export", {"items": items, "requested_by": str(user.user_id)})


def links(db: Session, user: User, export_id: uuid.UUID) -> dict:
    e = db.get(ExportFile, export_id)
    if not e or e.design.case.lab_id != user.lab_id:
        raise HTTPException(404, "Export not found.")
    st = get_storage()
    case = e.design.case
    files = []
    for key, name in ((e.stl_key, f"case{case.case_number}_export.zip"),
                      (e.metadata_key, f"case{case.case_number}_metadata.json")):
        if key:
            files.append({"name": name, "url": st.signed_url(key, name), "size": st.size(key)})
    return {"export_id": str(e.export_id), "design_id": str(e.design_id), "created_at": e.created_at,
            "files": files}


class ExportService:
    """ExportService of the coding architecture diagram (requests and download links; the bundle is written by
    StlExporter in the pipeline)."""
    request = staticmethod(request)
    links = staticmethod(links)
