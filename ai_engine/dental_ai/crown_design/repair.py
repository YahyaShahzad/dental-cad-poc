"""MeshRepairer «control» (UC3, UC7): closes holes and makes the crown mesh watertight before export. Not part
of the POC (scans are only welded with trimesh merge_vertices at load, dental_ai.io)."""
from ..not_in_poc import not_in_poc


class MeshRepairer:
    def repair(self, mesh):
        not_in_poc("Mesh repair")

    def is_watertight(self, mesh) -> bool:
        not_in_poc("Mesh repair")
