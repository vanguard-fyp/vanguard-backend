"""Admin-created officers get a Supabase Auth invite, not an admin-set password.

Sign-in looks the profile up by the auth user's id, so the public.users row
must take that id. A failed profile save must not leave an orphan auth user.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.models.auth import SetPasswordRequest
from app.models.user import UserCreate
from app.services.auth import auth_service
from app.services.user import user_service

PAYLOAD = UserCreate(
    name="Aina", email="Aina@NADMA.gov.my", phone_number="012-345 6789",
    agency="NADMA Malaysia", role="Disaster Management Officer",
)
AUTH_ID = "11111111-1111-1111-1111-111111111111"


def _client(existing=None, inserted=None, insert_error=None):
    sb = MagicMock()
    sb.table.return_value.select.return_value.ilike.return_value.limit.return_value.execute.return_value = \
        SimpleNamespace(data=existing or [])
    insert = sb.table.return_value.insert.return_value.execute
    if insert_error:
        insert.side_effect = insert_error
    else:
        insert.return_value = SimpleNamespace(data=[inserted or {"id": AUTH_ID}])
    sb.auth.admin.invite_user_by_email.return_value = SimpleNamespace(user=SimpleNamespace(id=AUTH_ID))
    return sb


def test_create_invites_and_links_profile_to_auth_id():
    sb = _client()
    with patch.object(user_service, "require_supabase", return_value=sb):
        user_service.create_user(PAYLOAD)

    email, opts = sb.auth.admin.invite_user_by_email.call_args.args
    assert email == "aina@nadma.gov.my"
    assert opts["redirect_to"].endswith("/set-password")
    row = sb.table.return_value.insert.call_args.args[0]
    assert row["id"] == AUTH_ID and row["email"] == "aina@nadma.gov.my"
    assert "password" not in row


def test_duplicate_email_is_rejected_before_inviting():
    sb = _client(existing=[{"id": "x"}])
    with patch.object(user_service, "require_supabase", return_value=sb), pytest.raises(HTTPException) as e:
        user_service.create_user(PAYLOAD)
    assert e.value.status_code == 409
    sb.auth.admin.invite_user_by_email.assert_not_called()


def test_failed_profile_save_removes_the_auth_user():
    sb = _client(insert_error=RuntimeError("db down"))
    with patch.object(user_service, "require_supabase", return_value=sb), pytest.raises(HTTPException):
        user_service.create_user(PAYLOAD)
    sb.auth.admin.delete_user.assert_called_once_with(AUTH_ID)


def test_already_registered_email_is_a_conflict():
    sb = _client()
    sb.auth.admin.invite_user_by_email.side_effect = Exception("A user with this email address has already been registered")
    with patch.object(user_service, "require_supabase", return_value=sb), pytest.raises(HTTPException) as e:
        user_service.create_user(PAYLOAD)
    assert e.value.status_code == 409
    sb.table.return_value.insert.assert_not_called()


def _resend_client(last_sign_in):
    sb = MagicMock()
    sb.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = \
        SimpleNamespace(data=[{"id": AUTH_ID, "email": "aina@nadma.gov.my", "name": "Aina"}])
    sb.auth.admin.get_user_by_id.return_value = SimpleNamespace(user=SimpleNamespace(id=AUTH_ID, last_sign_in_at=last_sign_in))
    sb.auth.admin.invite_user_by_email.return_value = SimpleNamespace(user=SimpleNamespace(id=AUTH_ID))
    return sb


def test_resend_invite_for_pending_user():
    sb = _resend_client(None)
    with patch.object(user_service, "require_supabase", return_value=sb):
        user_service.resend_invite(AUTH_ID)
    sb.auth.admin.invite_user_by_email.assert_called_once()


def test_resend_invite_refused_once_signed_in():
    sb = _resend_client("2026-11-10T09:00:00+08:00")
    with patch.object(user_service, "require_supabase", return_value=sb), pytest.raises(HTTPException) as e:
        user_service.resend_invite(AUTH_ID)
    assert e.value.status_code == 409
    sb.auth.admin.invite_user_by_email.assert_not_called()


def test_delete_also_removes_auth_account():
    sb = MagicMock()
    with patch.object(user_service, "require_supabase", return_value=sb):
        user_service.delete_user(AUTH_ID)
    sb.auth.admin.delete_user.assert_called_once_with(AUTH_ID)


def _pw_client(profile):
    sb = MagicMock()
    sb.auth.get_user.return_value = SimpleNamespace(user=SimpleNamespace(id=AUTH_ID))
    sb.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = \
        SimpleNamespace(data=[profile] if profile else [])
    return sb


def test_set_password_updates_the_token_owner_only():
    sb = _pw_client({"id": AUTH_ID, "email": "aina@nadma.gov.my", "status": "Active"})
    with patch.object(auth_service, "require_supabase", return_value=sb):
        res = auth_service.set_invited_password(SetPasswordRequest(access_token="t" * 40, password="s3cure-pass"))
    sb.auth.admin.update_user_by_id.assert_called_once_with(AUTH_ID, {"password": "s3cure-pass"})
    assert res["email"] == "aina@nadma.gov.my"


def test_set_password_rejects_bad_token():
    sb = MagicMock()
    sb.auth.get_user.side_effect = Exception("invalid JWT")
    with patch.object(auth_service, "require_supabase", return_value=sb), pytest.raises(HTTPException) as e:
        auth_service.set_invited_password(SetPasswordRequest(access_token="t" * 40, password="s3cure-pass"))
    assert e.value.status_code == 401
    sb.auth.admin.update_user_by_id.assert_not_called()


def test_set_password_requires_staff_profile():
    sb = _pw_client(None)
    with patch.object(auth_service, "require_supabase", return_value=sb), pytest.raises(HTTPException) as e:
        auth_service.set_invited_password(SetPasswordRequest(access_token="t" * 40, password="s3cure-pass"))
    assert e.value.status_code == 403
    sb.auth.admin.update_user_by_id.assert_not_called()


def test_short_password_rejected_by_model():
    with pytest.raises(ValueError):
        SetPasswordRequest(access_token="t" * 40, password="short")
