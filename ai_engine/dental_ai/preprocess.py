"""Preprocessor: flat-base removal and 16,000-face simplification (notebook cell 141, logic unchanged)."""
import numpy as np
import pyfqmr
import trimesh


def remove_base(V, F, force=None):
    """Returns (V, F, info). force=None: remove only if the flat end is >= 10% of the area.

    Geometry decisions are identical to the notebook. Use remove_base_tracked() to also get the original
    index of every kept face.
    """
    Vi, Fi, info, _ = remove_base_tracked(V, F, force=force)
    return Vi, Fi, info


def remove_base_tracked(V, F, force=None):
    """remove_base() plus explicit original-face identity tracking (docs/SEGMENTATION_TRANSFER.md §2).

    Returns (V, F, info, kept) where kept[i] is the index in the INPUT mesh of output face i, or -1 for a face
    that trimesh's hole repair added (it has no original). The output geometry is produced by exactly the same
    trimesh calls as before, so the model input (and parity) is unchanged; the index map is built alongside
    from the same connected-component call and then verified triangle by triangle (exact coordinates).
    """
    mm = trimesh.Trimesh(V, F, process=False)
    _, ev = np.linalg.eigh(np.cov(V.T)); ax = ev[:, 0]                # thin axis of the model
    h = V @ ax; n = mm.face_normals @ ax; fc = h[F].mean(1); best = None
    for end in (h.min(), h.max()):                                    # the end with the bigger flat area is the base
        mask = (np.abs(n) > 0.95) & (np.abs(fc - end) < 1.0)
        area = mm.area_faces[mask].sum()
        if best is None or area > best[0]: best = (area, mask)
    ratio = float(best[0] / mm.area_faces.sum())
    info = {"flat_base_ratio": round(ratio, 4), "applied": False, "faces_removed": 0, "forced": force}
    if force is False or (force is None and ratio < 0.10):
        return V, F, info, np.arange(len(F))
    survivors = np.flatnonzero(~best[1])                              # update_faces keeps face order
    mm.update_faces(~best[1]); mm.remove_unreferenced_vertices()
    # same call trimesh.graph.split makes, so components[i] is the source of parts[i]
    components = trimesh.graph.connected_components(edges=mm.face_adjacency, nodes=np.arange(len(mm.faces)), min_len=1)
    parts = mm.split(only_watertight=False)
    chosen = max(range(len(parts)), key=lambda i: len(parts[i].faces))
    mm = parts[chosen]
    comp = np.asarray(components[chosen])
    Vo, Fo = np.asarray(mm.vertices, float), np.asarray(mm.faces)
    if len(Fo) < len(comp) or not np.array_equal(Vo[Fo[:len(comp)]], V[F[survivors[comp]]]):
        raise RuntimeError("base removal: kept faces could not be traced to the original mesh")
    kept = np.full(len(Fo), -1, dtype=np.int64)
    kept[:len(comp)] = survivors[comp]
    removed = len(F) - len(comp)
    info.update(applied=True, faces_removed=int(removed), faces_kept=int(len(Fo)),
                faces_added_by_hole_repair=int(len(Fo) - len(comp)), identity_tracking="index")
    return Vo, Fo, info, kept


def simplify16k(V, F):
    s = pyfqmr.Simplify(); s.setMesh(V, F)
    s.simplify_mesh(target_count=16000, aggressiveness=3, preserve_border=True, verbose=0, max_iterations=2000)
    v, f, _ = s.getMesh()
    t = trimesh.Trimesh(vertices=v, faces=f)
    if len(t.faces) > 16000:
        np.random.seed(0)
        _, fi = trimesh.sample.sample_surface_even(t, 16000)
        t = trimesh.Trimesh(vertices=t.vertices, faces=t.faces[fi])
    return np.asarray(t.vertices, float), np.asarray(t.faces)


class Preprocessor:
    """Preprocessor «control» of the class diagram: clean (flat-base removal + 16,000-face simplification) and
    align (24-rotation orientation search, orientation.search). Wraps the functions above without changing them."""

    def __init__(self, target_faces: int = 16000):
        if target_faces != 16000:  # the model was trained on 16k-face meshes (AI rules)
            raise ValueError("Preprocessor.target_faces is fixed at 16000")
        self.target_faces = target_faces

    def clean(self, V, F, force_base_removal=None):
        """Returns (V16, F16, base_info, kept): base removal is recorded in base_info (never silent)."""
        Vb, Fb, info, kept = remove_base_tracked(V, F, force=force_base_removal)
        V16, F16 = simplify16k(Vb, Fb)
        return V16, F16, info, kept

    @staticmethod
    def align(probs, C16, F16, force=None):
        from .orientation import search
        return search(probs, C16, F16, force=force)
