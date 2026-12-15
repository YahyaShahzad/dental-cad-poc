"""ReportService of the coding architecture diagram: builds the case report from the facts sheet with a
ReportWriter (LLM with guardrails, template fallback). Runs as the last module of the analysis chain."""
from ..report.writer import get_writer


def build(db, case, job) -> dict:
    from ..report import generate
    return generate.build_and_store(db, case, job)


class ReportService:
    build = staticmethod(build)
    writer = staticmethod(get_writer)
