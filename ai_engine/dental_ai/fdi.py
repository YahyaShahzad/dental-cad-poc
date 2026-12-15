"""FdiNumbering: model class <-> FDI tooth number (notebook cells 117/141, upstream teeth_numbering).

Class 0 = gum. Classes 1..8 = quadrant 1 (upper) / 3 (lower), 1 = third molar .. 8 = central incisor.
Classes 9..16 = quadrant 2 (upper) / 4 (lower), 9 = central incisor .. 16 = third molar.
Do not change this mapping.
"""
NUM_CLASSES = 17
JAWS = ("upper", "lower")


def class_to_fdi(c: int, jaw: str) -> int:
    if jaw not in JAWS:
        raise ValueError("jaw must be 'upper' or 'lower'")
    if not 1 <= c <= 16:
        raise ValueError("class must be 1..16 (0 is gum)")
    q = (1 if c <= 8 else 2) if jaw == "upper" else (3 if c <= 8 else 4)
    return q * 10 + ((9 - c) if c <= 8 else (c - 8))


def fdi_to_class(fdi: int, jaw: str) -> int:
    table = {class_to_fdi(c, jaw): c for c in range(1, NUM_CLASSES)}
    if fdi not in table:
        raise ValueError(f"FDI {fdi} is not a tooth of the {jaw} jaw")
    return table[fdi]


def jaw_of_fdi(fdi: int) -> str:
    q = fdi // 10
    if q in (1, 2):
        return "upper"
    if q in (3, 4):
        return "lower"
    raise ValueError(f"not a permanent-tooth FDI number: {fdi}")


def neighbours(fdi: int) -> dict:
    """Mesial and distal neighbour FDI numbers (no gap bridging). None if none exists."""
    q, n = divmod(fdi, 10)
    if q not in (1, 2, 3, 4) or not 1 <= n <= 8:
        raise ValueError(f"not a permanent-tooth FDI number: {fdi}")
    if n > 1:
        mesial = q * 10 + n - 1
    else:
        mesial = {1: 21, 2: 11, 3: 41, 4: 31}[q]
    distal = q * 10 + n + 1 if n < 8 else None
    return {"mesial": mesial, "distal": distal}


class FdiNumbering:
    """FdiNumbering «control» of the class diagram: class index <-> FDI number (fixed mapping above), toRegions
    (one row per numbered tooth: fdi, face_count, confidence) and matches (is the target tooth present?)."""
    class_to_fdi = staticmethod(class_to_fdi)
    fdi_to_class = staticmethod(fdi_to_class)
    jaw_of_fdi = staticmethod(jaw_of_fdi)
    neighbours = staticmethod(neighbours)

    @staticmethod
    def to_regions(V, F, labels, conf, jaw: str) -> list[dict]:
        from .extraction import tooth_table
        return tooth_table(V, F, labels, conf, jaw)

    @staticmethod
    def matches(regions, target_fdi: int) -> bool:
        return any((r["fdi"] if isinstance(r, dict) else r.fdi) == target_fdi for r in regions)
