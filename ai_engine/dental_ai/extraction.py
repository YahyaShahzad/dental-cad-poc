"""Tooth extraction and per-tooth table (notebook tooth_mesh / export_tooth), original coordinates."""
import numpy as np
import trimesh

from .fdi import NUM_CLASSES, class_to_fdi


def tooth_mesh(V, F, labels, c):
    t = trimesh.Trimesh(V, F[labels == c], process=False); t.remove_unreferenced_vertices(); return t


def tooth_table(V, F, labels, conf, jaw):
    rows = []
    for c in range(1, NUM_CLASSES):
        if (labels == c).any():
            t = tooth_mesh(V, F, labels, c)
            try: ext = np.sort(t.bounding_box_oriented.extents)[::-1].round(1).tolist()
            except Exception: ext = np.sort(t.extents)[::-1].round(1).tolist()
            rows.append(dict(fdi=class_to_fdi(c, jaw), cls=c, faces=int((labels == c).sum()),
                             mean_conf=round(float(conf[labels == c].mean()), 2), size_mm=ext))
    return sorted(rows, key=lambda r: r["fdi"])


def export_tooth(V, F, labels, c, path):
    t = tooth_mesh(V, F, labels, c)
    t.export(path)
    return t


class StlExporter:
    """StlExporter «control» of the class diagram: writeStl (one tooth, original coordinates, mm) and
    writeMetadata (JSON next to the files). The POC exports teeth and labels, not a crown (crown design is not
    part of the POC)."""

    @staticmethod
    def write_stl(V, F, labels, c, path):
        return export_tooth(V, F, labels, c, path)

    @staticmethod
    def write_metadata(metadata: dict, path) -> None:
        import json
        with open(path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2, default=str)
