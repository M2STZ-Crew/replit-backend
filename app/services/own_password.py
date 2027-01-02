"""Is it the account's owner, or somebody with their unlocked phone? (v1.12.74)

The password is checked by signing in with it, as every password here. That sign-in
is ended again at once: one phone per account (one_device.py), and the one in hand
is to stay it.
"""

from __future__ import annotations

from app.core.exceptions import BadRequestError, ExternalServiceError
from app.core.logging import get_logger
from app.integrations.supabase_auth import AuthError, SupabaseAuthClient
from app.schemas.auth import AuthenticatedUser
from app.services import one_device, password_attempts

log = get_logger(__name__)


async def confirm(
    auth: SupabaseAuthClient, user: AuthenticatedUser, password: str, who: str
) -> None:
    """Raise a 400 ``wrong_password`` unless ``password`` is this account's; never a
    401, which the clients read as a sign-in that has run out. ``who`` tries it: their
    internet connection (limits.customer)."""
    email = user.email or ""
    password_attempts.check(email, who)
    one_device.keep(user.id, user.session_id)
    try:
        checked = await auth.sign_in_with_password(email=email, password=password)
    except AuthError as exc:
        password_attempts.failed(email, who)
        raise BadRequestError("The password is not right.", error_code="wrong_password") from exc
    password_attempts.succeeded(email, who)
    try:
        await auth.sign_out(access_token=checked["access_token"], scope="local")
    except (AuthError, ExternalServiceError):
        log.warning("password_check_left_signed_in", user_id=str(user.id))
