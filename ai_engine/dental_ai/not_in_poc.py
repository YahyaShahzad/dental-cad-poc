"""Pure-library counterpart of backend/app/not_in_poc.py (no web or database imports).

Structure-only classes (crown design, UC3.1) raise NotInPocError; the API answers 501 not_in_poc."""


class NotInPocError(NotImplementedError):
    def __init__(self, feature: str | None = None):
        super().__init__(f"{feature} is not part of the POC." if feature else "This feature is not part of the POC.")


def not_in_poc(feature: str | None = None):
    raise NotInPocError(feature)
