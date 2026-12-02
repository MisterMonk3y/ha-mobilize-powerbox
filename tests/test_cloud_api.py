"""Client cloud Mobilize, avec une session HTTP simulée (aucun appel réseau)."""
from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import parse_qs, urlparse

import pytest

# Valeurs factices : aucune vraie clé dans le dépôt
GIGYA_KEY = "gigya-key"
CLIENT_ID = "client-id"
FIREBASE_KEY = "firebase-key"


class FakeResponse:
    def __init__(self, status=200, payload=None, text=None):
        self.status_code = status
        self._payload = payload
        self.text = text if text is not None else json.dumps(payload)

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    """Rejoue des réponses par (méthode, fragment d'URL) et note les requêtes."""

    def __init__(self, routes):
        self.routes = routes  # liste de (method, url_part, response | callable)
        self.calls = []
        self.headers = {}

    def _match(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        for index, (m, part, response) in enumerate(self.routes):
            if m == method and part in url:
                if callable(response):
                    return response(url, **kwargs)
                if isinstance(response, list):
                    item = response.pop(0)
                    if not response:
                        self.routes.pop(index)
                    return item
                return response
        raise AssertionError(f"Requête inattendue {method} {url}")

    def post(self, url, **kwargs):
        return self._match("POST", url, **kwargs)

    def request(self, method, url, **kwargs):
        return self._match(method, url, **kwargs)

    def close(self):
        pass


def _token(refresh="refresh-2"):
    return FakeResponse(
        payload={
            "access_token": "st2.s.access",
            "id_token": "header.eyJhdXRoX3RpbWUiOjF9.sig",
            "refresh_token": refresh,
            "expires_in": 300,
        }
    )


FIREBASE_OK = FakeResponse(payload={"idToken": "firebase-token", "expiresIn": "3600"})


def _client(cloud_api, session, refresh="refresh-1", **kwargs):
    return cloud_api.MobilizeCloudClient(
        GIGYA_KEY, CLIENT_ID, FIREBASE_KEY, refresh, session=session, **kwargs
    )


def test_pkce_s256(cloud_api):
    verifier, challenge = cloud_api.generate_pkce()
    assert 43 <= len(verifier) <= 128
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    assert challenge == expected.rstrip(b"=").decode()


def test_authorize_url(cloud_api):
    url = cloud_api.build_authorize_url(GIGYA_KEY, CLIENT_ID, "chal", "st", "no")
    parsed = urlparse(url)
    assert parsed.path.endswith(f"/oidc/op/v1.0/{GIGYA_KEY}/authorize")
    query = parse_qs(parsed.query)
    assert query["redirect_uri"] == ["powerbox:/"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["response_type"] == ["code"]
    assert query["ui_locales"] == ["fr-FR"]


@pytest.mark.parametrize(
    "pasted", ["powerbox:/?code=abc&state=st", "powerbox:/?state=st&code=abc", "  abc  "]
)
def test_extract_code(cloud_api, pasted):
    assert cloud_api.extract_code(pasted, "st") == "abc"


@pytest.mark.parametrize(
    "pasted",
    ["", "powerbox:/?state=st", "powerbox:/?error=access_denied", "powerbox:/?code=a&state=x"],
)
def test_extract_code_errors(cloud_api, pasted):
    with pytest.raises(cloud_api.CloudAuthError):
        cloud_api.extract_code(pasted, "st")


def _secure_token(token="firebase-token", refresh="fb-2"):
    return FakeResponse(
        payload={"id_token": token, "refresh_token": refresh, "expires_in": "3600"}
    )


def _fb_client(cloud_api, session, **kwargs):
    kwargs.setdefault("firebase_refresh_token", "fb-1")
    return _client(cloud_api, session, **kwargs)


def test_generate_nonce_is_sha256_hex(cloud_api):
    raw, hashed = cloud_api.generate_nonce()
    assert hashed == hashlib.sha256(raw.encode()).hexdigest()


def test_login_opens_firebase_session_with_raw_nonce(cloud_api):
    gigya_refresh, firebase_refresh = [], []
    verify_ok = FakeResponse(
        payload={"idToken": "firebase-token", "refreshToken": "fb-1", "expiresIn": "3600"}
    )
    session = FakeSession(
        [("POST", "/token", _token("refresh-2")), ("POST", "verifyAssertion", verify_ok)]
    )
    client = _client(
        cloud_api,
        session,
        refresh=None,
        on_refresh_token=gigya_refresh.append,
        on_firebase_refresh_token=firebase_refresh.append,
    )
    client.exchange_code("code", "verifier", "raw-nonce")
    token_call = session.calls[0][2]["data"]
    assert token_call["grant_type"] == "authorization_code"
    assert token_call["code_verifier"] == "verifier"
    verify = session.calls[1][2]
    assert verify["json"]["postBody"].endswith("&providerId=oidc.gigya&nonce=raw-nonce")
    assert verify["headers"]["X-Android-Package"] == "com.renault.powerbox"
    assert verify["headers"]["X-Android-Cert"]
    assert gigya_refresh == ["refresh-2"]
    assert firebase_refresh == ["fb-1"]


def test_login_without_nonce_is_refused(cloud_api):
    session = FakeSession([("POST", "/token", _token())])
    with pytest.raises(cloud_api.CloudAuthError):
        _client(cloud_api, session, refresh=None).exchange_code("code", "verifier")


def test_firebase_session_renewed_without_renault_id(cloud_api):
    rotated = []
    session = FakeSession(
        [
            ("POST", "securetoken", _secure_token(refresh="fb-2")),
            ("GET", "/v2/users/charge-points-ids", FakeResponse(payload=["PBX-1"])),
        ]
    )
    client = _fb_client(cloud_api, session, on_firebase_refresh_token=rotated.append)
    assert client.get_charge_point_ids() == ["PBX-1"]
    assert rotated == ["fb-2"]
    refresh_call = session.calls[0][2]
    assert refresh_call["data"] == {"grant_type": "refresh_token", "refresh_token": "fb-1"}
    assert refresh_call["params"] == {"key": FIREBASE_KEY}
    headers = session.calls[1][2]["headers"]
    assert headers["Authorization"] == "Bearer firebase-token"
    assert "x-gigya-id_token" not in headers
    assert headers["X-Android-Package"] == "com.renault.powerbox"


def test_gigya_header_when_requested(cloud_api):
    session = FakeSession(
        [
            ("POST", "securetoken", _secure_token()),
            ("POST", "/token", _token()),
            ("GET", "charge-points-ids", FakeResponse(payload=[])),
        ]
    )
    client = _fb_client(cloud_api, session, gigya_header=cloud_api.GIGYA_HEADER_ACCESS_TOKEN)
    client.get_charge_point_ids()
    assert session.calls[2][2]["headers"]["x-gigya-id_token"] == "st2.s.access"


def test_tokens_are_reused(cloud_api):
    session = FakeSession(
        [
            ("POST", "securetoken", _secure_token()),
            ("GET", "charge-points-ids", FakeResponse(payload=["PBX-1"])),
        ]
    )
    client = _fb_client(cloud_api, session)
    client.get_charge_point_ids()
    client.get_charge_point_ids()
    assert [c[0] for c in session.calls] == ["POST", "GET", "GET"]


def test_missing_firebase_session_is_auth_error(cloud_api):
    session = FakeSession([])
    with pytest.raises(cloud_api.CloudAuthError):
        _client(cloud_api, session).get_charge_point_ids()
    assert session.calls == []


def test_expired_firebase_session_is_auth_error(cloud_api):
    expired = FakeResponse(400, payload={"error": {"message": "TOKEN_EXPIRED"}})
    session = FakeSession([("POST", "securetoken", expired)])
    with pytest.raises(cloud_api.CloudAuthError, match="TOKEN_EXPIRED"):
        _fb_client(cloud_api, session).get_charge_point_ids()


def test_401_retries_once_with_fresh_tokens(cloud_api):
    session = FakeSession(
        [
            ("POST", "securetoken", [_secure_token(), _secure_token("firebase-token-2")]),
            (
                "GET",
                "charge-points-ids",
                [FakeResponse(401, payload={}), FakeResponse(payload=["PBX-1"])],
            ),
        ]
    )
    assert _fb_client(cloud_api, session).get_charge_point_ids() == ["PBX-1"]
    assert session.calls[3][2]["headers"]["Authorization"] == "Bearer firebase-token-2"


def test_401_twice_is_auth_error(cloud_api):
    session = FakeSession(
        [
            ("POST", "securetoken", _secure_token()),
            ("GET", "charge-points-ids", FakeResponse(401, payload={})),
        ]
    )
    with pytest.raises(cloud_api.CloudAuthError):
        _fb_client(cloud_api, session).get_charge_point_ids()


def test_server_error_is_cloud_error(cloud_api):
    session = FakeSession(
        [
            ("POST", "securetoken", _secure_token()),
            ("GET", "charge-points-ids", FakeResponse(502, payload={})),
        ]
    )
    with pytest.raises(cloud_api.CloudError) as err:
        _fb_client(cloud_api, session).get_charge_point_ids()
    assert not isinstance(err.value, cloud_api.CloudAuthError)


def test_firestore_config_parsing(cloud_api):
    document = {
        "name": "projects/x/databases/(default)/documents/chargePoints/PBX-1",
        "fields": {
            "chargePointConfig": {
                "mapValue": {
                    "fields": {
                        "EcoModeDates": {
                            "stringValue": "2026-12-02T00:04:00.000Z,2026-12-02T06:04:00.000Z"
                        },
                        "SmartCharge": {"stringValue": "true"},
                        "SocMinLevel": {"stringValue": "0"},
                    }
                }
            },
            "online": {"booleanValue": True},
        },
    }
    session = FakeSession(
        [
            ("POST", "securetoken", _secure_token()),
            ("GET", "firestore.googleapis.com", FakeResponse(payload=document)),
        ]
    )
    config = _fb_client(cloud_api, session).get_charge_point_config("PBX-1")
    assert config == {
        "EcoModeDates": "2026-12-02T00:04:00.000Z,2026-12-02T06:04:00.000Z",
        "SmartCharge": "true",
        "SocMinLevel": "0",
    }
    assert session.calls[1][1].endswith("/documents/chargePoints/PBX-1")


def test_set_smart_charge_body(cloud_api):
    session = FakeSession(
        [
            ("POST", "securetoken", _secure_token()),
            ("POST", "/SmartCharge", FakeResponse(payload="true", text='"true"')),
        ]
    )
    client = _fb_client(cloud_api, session)
    assert client.set_smart_charge("PBX-1", True, "a,b", 0) is True
    method, url, kwargs = session.calls[1]
    assert url.endswith("/v2/charge-points/PBX-1/SmartCharge")
    assert kwargs["json"] == {"value": True, "dates": "a,b", "socMinLevel": 0.0}


def test_no_secret_in_error_messages(cloud_api):
    refused = FakeResponse(400, payload={"error": {"message": "INVALID_REFRESH_TOKEN"}})
    session = FakeSession([("POST", "securetoken", refused)])
    client = _fb_client(cloud_api, session, firebase_refresh_token="super-secret-refresh")
    with pytest.raises(cloud_api.CloudAuthError) as err:
        client.get_charge_point_ids()
    assert "super-secret-refresh" not in str(err.value)


def test_jwt_claims(cloud_api):
    assert cloud_api.jwt_claims("header.eyJhdXRoX3RpbWUiOjF9.sig") == {"auth_time": 1}
    assert cloud_api.jwt_claims("opaque") == {}


def test_effective_keys_prefer_user_values(cloud_api, monkeypatch):
    monkeypatch.setattr(cloud_api, "DEFAULT_GIGYA_API_KEY", "dg")
    monkeypatch.setattr(cloud_api, "DEFAULT_OIDC_CLIENT_ID", "dc")
    monkeypatch.setattr(cloud_api, "DEFAULT_FIREBASE_API_KEY", "df")
    assert cloud_api.has_default_keys()
    assert cloud_api.effective_keys() == ("dg", "dc", "df")
    assert cloud_api.effective_keys("g", None, "") == ("g", "dc", "df")
    monkeypatch.setattr(cloud_api, "DEFAULT_FIREBASE_API_KEY", "")
    assert not cloud_api.has_default_keys()
