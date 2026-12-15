"""IdentityGateway «boundary» (UC01, UC19, UC20): the external identity provider (registerAccount, inviteAccount,
verifyToken) and SignInService, the provider's hosted sign-in and e-mail service.

Not part of the POC: the POC signs users in with a local password (services/auth_service.py, JWT cookie).
These classes keep the diagram structure; every operation raises NotInPocError (501)."""
from ..not_in_poc import not_in_poc


class IdentityGateway:
    def __init__(self, provider: str = "none (POC uses local passwords)"):
        self.provider = provider

    def register_account(self, email: str, password: str, name: str) -> str:
        """UC19: create the account at the provider; returns the identity id."""
        not_in_poc("External sign-in")

    def invite_account(self, email: str) -> str:
        """UC14: create an invited account at the provider."""
        not_in_poc("External sign-in")

    def verify_token(self, id_token: str) -> str:
        """UC01, UC20: check a provider idToken; returns the identity id (app_user.identity_id)."""
        not_in_poc("External sign-in")


class SignInService:
    """External «boundary»: the provider's sign-in page and e-mail sender."""

    def __init__(self, provider_url: str = ""):
        self.provider_url = provider_url

    def show_sign_in(self, redirect_url: str) -> str:
        not_in_poc("External sign-in")

    def authenticate(self, email: str, password: str) -> str:
        not_in_poc("External sign-in")

    def send_verification_email(self, email: str, link: str) -> None:
        not_in_poc("E-mail sending")

    def send_invitation_email(self, email: str, link: str) -> None:
        not_in_poc("E-mail sending")
