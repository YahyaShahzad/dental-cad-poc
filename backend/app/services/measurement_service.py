"""MeasurementService of the coding architecture diagram: starts the tooth analysis and reads its results.

It groups the existing modules: analysis_service (gum line, margin, contacts, insertion, undercut, report jobs)
and dimensions_service (anatomical dimensions)."""
from . import analysis_service, dimensions_service


class MeasurementService:
    start = staticmethod(analysis_service.start)
    enqueue = staticmethod(analysis_service.enqueue)
    dimensions_result = staticmethod(dimensions_service.result_for)
