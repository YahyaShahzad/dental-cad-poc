"""DimensionFitter «control» (UC3.1 Determine crown dimensions). Not part of the POC.

The POC measures the dimensions of the existing tooth (dental_ai.analysis.dimensions.measure: mesiodistal
width, buccolingual width, crown height); fitting a crown to such values is what this class would do."""
from ..not_in_poc import not_in_poc


class DimensionFitter:
    def set_border(self, margin, template):
        """Returns the crown border curve fitted to the margin line."""
        not_in_poc("Crown dimensions")

    def set_mesiodistal_width(self, crown, space):
        not_in_poc("Crown dimensions")

    def set_buccolingual_width(self, crown, space):
        not_in_poc("Crown dimensions")

    def set_crown_height(self, crown, space):
        not_in_poc("Crown dimensions")
