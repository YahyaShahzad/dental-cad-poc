"""CementGapBuilder «control» (UC3.1): offsets the die surface inside the margin by the cement gap. Not part of
the POC."""
from ..not_in_poc import not_in_poc


class CementGapBuilder:
    def __init__(self, gap_mm: float = 0.05):
        self.gap_mm = gap_mm

    def apply(self, region, margin, gap_mm: float | None = None):
        not_in_poc("Cement gap")
