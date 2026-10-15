"""Officer login must not sign in on the shared service-role client.

supabase-py switches a client's database Authorization header to the user's
token after sign_in_with_password; doing that on the shared client made every
later backend query run as role `authenticated` (permission denied on
hazard_predictions / incident_assessments).
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.models.auth import LoginRequest
from app.services.auth import auth_service

USER = {"id": "u1", "name": "Officer", "email": "o@x.my", "role": "NADMA Lead Officer", "status": "Active", "agency": "NADMA"}


def test_login_signs_in_on_a_separate_client():
    shared = MagicMock(name="shared_service_role_client")
    shared.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = SimpleNamespace(data=[USER])
    auth_client = MagicMock(name="throwaway_auth_client")
    auth_client.auth.sign_in_with_password.return_value = SimpleNamespace(user=SimpleNamespace(id="u1"))

    with patch.object(auth_service, "require_supabase", return_value=shared), \
         patch.object(auth_service, "new_auth_client", return_value=auth_client):
        res = auth_service.login_officer(LoginRequest(email="O@x.my", password="pw"))

    assert res.user["id"] == "u1"
    auth_client.auth.sign_in_with_password.assert_called_once()
    shared.auth.sign_in_with_password.assert_not_called()  # shared client keeps the service-role key
