"""ConstraintChecker and GeometryValidator «control» (UC3, UC3.1). Not part of the POC.

Both return a list of warnings (material minimum thickness from MaterialRule, geometry checks)."""
from ..not_in_poc import not_in_poc


class ConstraintChecker:
    def check(self, crown, rule) -> list:
        not_in_poc("Crown constraint check")

    def check_thickness(self, crown, rule) -> list:
        not_in_poc("Crown constraint check")


class GeometryValidator:
    def validate(self, crown, rule) -> list:
        not_in_poc("Crown geometry validation")
