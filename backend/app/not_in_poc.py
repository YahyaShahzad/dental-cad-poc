"""Structure-only classes for features outside the POC scope (CLAUDE.md "Scope").

Diagram classes such as LabService, InvitationService or IdentityGateway exist with their diagram operations so
the code follows the Milestone 2 class diagram, but every operation raises NotInPocError. The API turns it into
HTTP 501 with error code `not_in_poc` (main.py), the same answer as the stub endpoints."""

NOT_IN_POC = "This feature is not part of the POC."


class NotInPocError(NotImplementedError):
    def __init__(self, feature: str | None = None):
        super().__init__(f"{feature} is not part of the POC." if feature else NOT_IN_POC)


def not_in_poc(feature: str | None = None):
    raise NotInPocError(feature)
