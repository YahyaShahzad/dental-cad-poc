"""ContactAdjuster and OcclusionAdjuster «control» (UC3.1). Not part of the POC.

The POC measures mesial/distal contacts (dental_ai.analysis.contacts); adjusting a crown to them is not built."""
from ..not_in_poc import not_in_poc


class ContactAdjuster:
    def adjust_contacts(self, crown, neighbours):
        not_in_poc("Contact adjustment")


class OcclusionAdjuster:
    def adjust_clearance(self, crown, antagonist):
        not_in_poc("Occlusion adjustment")
