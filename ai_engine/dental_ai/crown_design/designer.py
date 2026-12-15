"""CrownDesigner «control» (UC3, UC3.1): runs the 13 crown-design steps in order. Not part of the POC."""
from ..not_in_poc import not_in_poc


class CrownDesigner:
    def design(self, region, template, rule):
        """region: target tooth (prepared die) mesh; template: ToothTemplate mesh; rule: MaterialRule.
        Returns the crown mesh."""
        not_in_poc("Crown design")
