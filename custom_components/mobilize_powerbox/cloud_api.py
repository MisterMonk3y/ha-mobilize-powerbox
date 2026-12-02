"""Client de l'API cloud Mobilize (appli My PowerBox), non officielle.

Chaîne d'authentification :
1. Renault ID (SAP Gigya, OIDC) : code d'autorisation + PKCE + nonce haché. Le code
   s'obtient par e-mail et mot de passe (comme la page Renault ID) ou en collant
   l'URL `powerbox:/?code=...` d'une connexion faite dans un navigateur.
2. Firebase Auth : l'`id_token` Gigya est échangé une seule fois contre une session
   Firebase, renouvelée ensuite avec son propre `refresh_token`.
3. API REST `egw-proxy-api` et Firestore avec le jeton Firebase.

Les identifiants publics de l'appli sont fournis par défaut (remplaçables).
Aucun mot de passe n'est conservé et aucun jeton n'est jamais journalisé.

Module sans dépendance à Home Assistant (appels bloquants `requests`, à lancer dans
l'executor) pour pouvoir être utilisé par le script de preuve de concept.
"""
from __future__ import annotations

import base64
from collections.abc import Callable
import hashlib
import json
import logging
import secrets
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import requests

_LOGGER = logging.getLogger(__name__)

GIGYA_OIDC_BASE = "https://gigya-prod-eu1.idconnect.renaultgroup.com/oidc/op/v1.0/{api_key}"
GIGYA_HOST = "https://gigya-prod-eu1.idconnect.renaultgroup.com"
GIGYA_ACCOUNTS_BASE = "https://accounts.eu1.gigya.com"
IDCONNECT_BASE = "https://idconnect.renaultgroup.com"
IDCONNECT_CONSENTS = IDCONNECT_BASE + "/wired/commerce/v1/persons/{person_id}/oidc-consents"
# Clé publique de la page Renault ID (config de idconnect.renaultgroup.com)
RENAULT_ID_USER_KEY = "AHw8Djb00NzN"
GIGYA_INVALID_LOGIN = 403042
REDIRECT_URI = "powerbox:/"
UI_LOCALES = "fr-FR"
OIDC_SCOPE ="openid email profile personId lang renaultGroupFull basic contact address"
FIREBASE_VERIFY_ASSERTION = (
    "https://www.googleapis.com/identitytoolkit/v3/relyingparty/verifyAssertion"
)
FIREBASE_SECURE_TOKEN = "https://securetoken.googleapis.com/v1/token"
FIREBASE_PROVIDER = "oidc.gigya"
FIREBASE_PROJECT = "irn-77354-ope-99"
FIRESTORE_DOC = (
    "https://firestore.googleapis.com/v1/projects/"
    + FIREBASE_PROJECT
    + "/databases/(default)/documents/chargePoints/{charge_point_id}"
)
EGW_BASE = "https://egw-proxy-api.ope.apps.renault.com"

# Jeton Gigya à envoyer dans l'en-tête x-gigya-id_token. Inutile (lecture et écriture
# testées sans, 02/12/2026) : sans lui, seule la session Firebase sert après connexion
GIGYA_HEADER_ACCESS_TOKEN = "access_token"
GIGYA_HEADER_ID_TOKEN = "id_token"
GIGYA_HEADER_NONE = "none"

# Identifiants publics de l'appli My PowerBox : les mêmes pour tous les utilisateurs,
# en clair dans l'APK, et inutiles sans connexion Renault ID. Ils peuvent être
# remplacés dans les options si Renault les change. Vides = saisie obligatoire.
# Relevés dans l'APK com.renault.powerbox (libapp.so et resources.arsc), 02/12/2026.
DEFAULT_GIGYA_API_KEY = (
    "3_VgdkgtIRH3AdHvJm-cjV2ug2EFE0lxt0IJzMC4MFqZjFpn_GYFXVdNZ19L7wZX0N"
)
DEFAULT_OIDC_CLIENT_ID = "6h2MvexWS8kNqMNV9CqwH3yX"
DEFAULT_FIREBASE_API_KEY = "AIzaSyC-dfe0t0NylSJNTogAjG6ongM2DEUh8yg"

# La clé Firebase est restreinte à l'appli Android : Google exige le nom du paquet
# et l'empreinte SHA-1 du certificat de signature de l'APK (publique, dans l'APK)
ANDROID_PACKAGE = "com.renault.powerbox"
ANDROID_CERT_SHA1 = "105038a239106058605a4bc0fa9571d79804403c"
ANDROID_APP_HEADERS = {
    "X-Android-Package": ANDROID_PACKAGE,
    "X-Android-Cert": ANDROID_CERT_SHA1,
}

TIMEOUT = 20
TOKEN_MARGIN = 120  # secondes : on renouvelle un jeton avant son expiration


class CloudError(Exception):
    """Erreur de l'API cloud (réseau, réponse inattendue)."""


class CloudAuthError(CloudError):
    """Session Renault ID expirée ou refusée : il faut se reconnecter."""


class CloudInvalidCredentials(CloudAuthError):
    """E-mail ou mot de passe Renault ID refusé."""


class CloudLoginStepRequired(CloudAuthError):
    """Renault ID exige une étape navigateur (vérification, CGU...) : connexion par URL."""


def effective_keys(
    gigya_api_key: str | None = None,
    oidc_client_id: str | None = None,
    firebase_api_key: str | None = None,
) -> tuple[str, str, str]:
    """Clés à utiliser : celles saisies par l'utilisateur, sinon celles de l'appli."""
    return (
        gigya_api_key or DEFAULT_GIGYA_API_KEY,
        oidc_client_id or DEFAULT_OIDC_CLIENT_ID,
        firebase_api_key or DEFAULT_FIREBASE_API_KEY,
    )


def has_default_keys() -> bool:
    """Les clés de l'appli sont-elles fournies par l'intégration ?"""
    return all((DEFAULT_GIGYA_API_KEY, DEFAULT_OIDC_CLIENT_ID, DEFAULT_FIREBASE_API_KEY))


def generate_nonce() -> tuple[str, str]:
    """Retourne (nonce brut, SHA-256 hex).

    Le hachage part dans /authorize et se retrouve dans l'id_token ; Firebase
    exige le nonce brut et vérifie qu'il correspond. Le brut est à conserver
    tant que la session dure : l'id_token renouvelé garde le même nonce.
    """
    raw = secrets.token_urlsafe(32)
    return raw, hashlib.sha256(raw.encode("ascii")).hexdigest()


def generate_pkce() -> tuple[str, str]:
    """Retourne (code_verifier, code_challenge S256)."""
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_authorize_url(
    gigya_api_key: str, client_id: str, code_challenge: str, state: str, nonce: str
) -> str:
    """URL de connexion Renault ID à ouvrir dans un navigateur."""
    params = {
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": OIDC_SCOPE,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "state": state,
        "nonce": nonce,
        # Sans langue, la page Renault ID reste sur « loading... please wait »
        "ui_locales": UI_LOCALES,
    }
    return f"{GIGYA_OIDC_BASE.format(api_key=gigya_api_key)}/authorize?{urlencode(params)}"


def extract_code(pasted: str, expected_state: str | None = None) -> str:
    """Extrait le code d'autorisation de l'URL `powerbox:/?code=...` collée.

    Accepte aussi le code seul.
    """
    pasted = (pasted or "").strip()
    if not pasted:
        raise CloudAuthError("URL de retour vide")
    if "code=" not in pasted:
        if "/" in pasted or "?" in pasted or " " in pasted:
            raise CloudAuthError("Aucun code d'autorisation dans l'URL collée")
        return pasted
    query = urlparse(pasted).query or pasted.split("?", 1)[-1]
    params = parse_qs(query)
    if "error" in params:
        raise CloudAuthError(f"Connexion refusée : {params['error'][0]}")
    code = (params.get("code") or [""])[0]
    if not code:
        raise CloudAuthError("Aucun code d'autorisation dans l'URL collée")
    state = (params.get("state") or [None])[0]
    if expected_state and state and state != expected_state:
        raise CloudAuthError("Le paramètre state ne correspond pas à cette connexion")
    return code


def jwt_claims(token: str | None) -> dict[str, Any]:
    """Décode (sans vérifier) la charge utile d'un JWT. Ne jamais journaliser le jeton."""
    if not token or token.count(".") != 2:
        return {}
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(payload))
    except (ValueError, json.JSONDecodeError):
        return {}


def _firestore_value(value: dict[str, Any]) -> Any:
    """Convertit une valeur typée Firestore en valeur Python."""
    if "stringValue" in value:
        return value["stringValue"]
    if "booleanValue" in value:
        return value["booleanValue"]
    if "integerValue" in value:
        return int(value["integerValue"])
    if "doubleValue" in value:
        return float(value["doubleValue"])
    if "timestampValue" in value:
        return value["timestampValue"]
    if "nullValue" in value:
        return None
    if "mapValue" in value:
        return {
            key: _firestore_value(item)
            for key, item in (value["mapValue"].get("fields") or {}).items()
        }
    if "arrayValue" in value:
        return [_firestore_value(item) for item in value["arrayValue"].get("values") or []]
    return None


class MobilizeCloudClient:
    """Client bloquant de l'API cloud Mobilize."""

    def __init__(
        self,
        gigya_api_key: str,
        oidc_client_id: str,
        firebase_api_key: str,
        refresh_token: str | None = None,
        *,
        on_refresh_token: Callable[[str], None] | None = None,
        firebase_refresh_token: str | None = None,
        on_firebase_refresh_token: Callable[[str], None] | None = None,
        raw_nonce: str | None = None,
        gigya_header: str = GIGYA_HEADER_NONE,
        session: requests.Session | None = None,
    ) -> None:
        self._gigya_api_key = gigya_api_key
        self._client_id = oidc_client_id
        self._firebase_api_key = firebase_api_key
        self._refresh_token = refresh_token
        self._on_refresh_token = on_refresh_token
        self._raw_nonce = raw_nonce
        self._firebase_refresh_token = firebase_refresh_token
        self._on_firebase_refresh_token = on_firebase_refresh_token
        self.gigya_header = gigya_header
        self._session = session or requests.Session()
        self._session.headers.update({"User-Agent": "HomeAssistant/MobilizePowerBox"})
        self._lock = threading.Lock()

        self._gigya_access_token: str | None = None
        self._gigya_id_token: str | None = None
        self._gigya_expires_at = 0.0
        self._firebase_token: str | None = None
        self._firebase_expires_at = 0.0
        # Infos non secrètes pour le diagnostic et la preuve de concept
        self.last_token_response_keys: list[str] = []
        self.refresh_token_rotated: bool | None = None

    # ------------------------------------------------------------------ OIDC
    @property
    def _oidc_base(self) -> str:
        return GIGYA_OIDC_BASE.format(api_key=self._gigya_api_key)

    @property
    def refresh_token(self) -> str | None:
        return self._refresh_token

    @property
    def firebase_refresh_token(self) -> str | None:
        return self._firebase_refresh_token

    @property
    def gigya_id_token(self) -> str | None:
        return self._gigya_id_token

    def _token_request(self, data: dict[str, str]) -> None:
        try:
            response = self._session.post(
                f"{self._oidc_base}/token", data=data, timeout=TIMEOUT
            )
        except requests.RequestException as err:
            raise CloudError(f"Renault ID injoignable : {type(err).__name__}") from err

        if response.status_code in (400, 401, 403):
            error = _json_or_empty(response).get("error", f"HTTP {response.status_code}")
            raise CloudAuthError(f"Renault ID a refusé le jeton : {error}")
        if response.status_code != 200:
            raise CloudError(f"Renault ID : HTTP {response.status_code}")

        payload = _json_or_empty(response)
        self.last_token_response_keys = sorted(payload)
        if "id_token" not in payload:
            raise CloudAuthError("Renault ID n'a pas renvoyé d'id_token")

        self._gigya_id_token = payload["id_token"]
        self._gigya_access_token = payload.get("access_token")
        self._gigya_expires_at = time.time() + float(payload.get("expires_in") or 300)

        new_refresh = payload.get("refresh_token")
        if new_refresh:
            self.refresh_token_rotated = new_refresh != self._refresh_token
            if new_refresh != self._refresh_token:
                self._refresh_token = new_refresh
                if self._on_refresh_token:
                    self._on_refresh_token(new_refresh)
        else:
            self.refresh_token_rotated = False

    @property
    def raw_nonce(self) -> str | None:
        return self._raw_nonce

    def exchange_code(
        self, code: str, code_verifier: str, raw_nonce: str | None = None
    ) -> None:
        """Échange le code contre les jetons Renault ID, puis ouvre la session Firebase.

        Firebase n'accepte le nonce d'une connexion qu'une seule fois : la session
        Firebase est ensuite renouvelée avec son propre refresh_token.
        """
        with self._lock:
            if raw_nonce:
                self._raw_nonce = raw_nonce
            self._token_request(
                {
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": REDIRECT_URI,
                    "client_id": self._client_id,
                    "code_verifier": code_verifier,
                }
            )
            self._exchange_firebase()

    # ------------------------------------------------------ e-mail + mot de passe
    def _gigya_call(self, endpoint: str, data: dict[str, str]) -> dict[str, Any]:
        try:
            response = self._session.post(
                f"{GIGYA_HOST}/{endpoint}", data={**data, "format": "json"}, timeout=TIMEOUT
            )
        except requests.RequestException as err:
            raise CloudError(f"Renault ID injoignable : {type(err).__name__}") from err
        payload = _json_or_empty(response)
        if response.status_code >= 500 or not isinstance(payload, dict):
            raise CloudError(f"Renault ID : HTTP {response.status_code}")
        return payload

    def login_with_password(self, email: str, password: str) -> None:
        """Connexion Renault ID par e-mail et mot de passe, comme la page web.

        Enregistre l'appareil, se connecte, récupère la signature du consentement
        déjà donné à l'appli, termine l'autorisation OIDC puis ouvre la session
        Firebase. Le mot de passe n'est pas conservé.
        """
        with self._lock:
            api_key = self._gigya_api_key
            payload = self._gigya_call(
                "accounts.webSdkBootstrap",
                {"apiKey": api_key, "pageURL": IDCONNECT_BASE + "/", "sdk": "js_latest"},
            )
            if payload.get("errorCode"):
                raise CloudError(f"Renault ID : {payload.get('errorMessage')}")

            payload = self._gigya_call(
                "accounts.login",
                {
                    "apiKey": api_key,
                    "loginID": email,
                    "password": password,
                    "sessionExpiration": "-2",
                    "targetEnv": "jssdk",
                },
            )
            error_code = payload.get("errorCode") or 0
            if error_code == GIGYA_INVALID_LOGIN:
                raise CloudInvalidCredentials("E-mail ou mot de passe incorrect")
            if error_code:
                raise CloudLoginStepRequired(
                    f"Renault ID demande une étape supplémentaire ({error_code} "
                    f"{payload.get('errorMessage', '')})"
                )
            session_info = payload.get("sessionInfo") or {}
            login_token = session_info.get("login_token") or session_info.get("cookieValue")
            uid = payload.get("UID")
            if not login_token or not uid:
                raise CloudError("Renault ID n'a pas ouvert de session")

            payload = self._gigya_call(
                "accounts.getJWT",
                {
                    "apiKey": api_key,
                    "login_token": login_token,
                    "fields": "data.personId,data.gigyaDataCenter",
                    "expiration": "600",
                },
            )
            session_jwt = payload.get("id_token")
            person_id = jwt_claims(session_jwt).get("data.personId")
            if not person_id:
                raise CloudLoginStepRequired("Compte Renault ID sans personId")

            verifier, challenge = generate_pkce()
            state = secrets.token_urlsafe(16)
            raw_nonce, nonce = generate_nonce()
            response = self._get_no_redirect(
                build_authorize_url(api_key, self._client_id, challenge, state, nonce)
            )
            query = parse_qs(urlparse(response.headers.get("Location", "")).query)
            context = (query.get("context") or [None])[0]
            scope = (query.get("scope") or [OIDC_SCOPE])[0]
            if not context:
                raise CloudError("Renault ID : autorisation impossible")

            signature = self._consent_signature(person_id, session_jwt, context, scope, uid)
            consent = json.dumps(
                {
                    "scope": scope,
                    "clientID": self._client_id,
                    "context": context,
                    "UID": uid,
                    "consent": True,
                },
                separators=(",", ":"),
            )
            response = self._get_no_redirect(
                f"{self._oidc_base}/authorize/continue",
                params={
                    "context": context,
                    "login_token": login_token,
                    "consent": consent,
                    "sig": signature,
                    "userKey": RENAULT_ID_USER_KEY,
                    "gig_ui_locales": UI_LOCALES,
                },
            )
            location = response.headers.get("Location", "")
            if not location.startswith("powerbox:"):
                error = parse_qs(urlparse(location).query).get("errorMessage", [""])[0]
                raise CloudLoginStepRequired(
                    f"Renault ID n'a pas délivré de code {error}".strip()
                )
            code = extract_code(location, state)

            self._raw_nonce = raw_nonce
            self._token_request(
                {
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": REDIRECT_URI,
                    "client_id": self._client_id,
                    "code_verifier": verifier,
                }
            )
            self._exchange_firebase()

    def _get_no_redirect(self, url: str, **kwargs: Any) -> requests.Response:
        try:
            return self._session.get(url, allow_redirects=False, timeout=TIMEOUT, **kwargs)
        except requests.RequestException as err:
            raise CloudError(f"Renault ID injoignable : {type(err).__name__}") from err

    def _consent_signature(
        self, person_id: str, session_jwt: str, context: str, scope: str, uid: str
    ) -> str:
        """Signature du consentement à l'appli, délivrée par l'API de la page Renault ID."""
        url = IDCONNECT_CONSENTS.format(person_id=person_id)
        params = {"context": context, "clientId": self._client_id, "scope": scope, "UID": uid}
        cookies = {"oneSession": session_jwt}
        try:
            response = self._session.get(url, params=params, cookies=cookies, timeout=TIMEOUT)
            signature = None
            if response.status_code == 200:
                signature = _json_or_empty(response).get("signature")
            if not signature:
                # Consentement jamais donné à l'appli : on le donne, comme la page web
                response = self._session.post(
                    url, params={**params, "consent": "true"}, cookies=cookies, timeout=TIMEOUT
                )
                if response.status_code < 300:
                    signature = _json_or_empty(response).get("signature")
        except requests.RequestException as err:
            raise CloudError(f"Renault ID injoignable : {type(err).__name__}") from err
        if not signature:
            raise CloudLoginStepRequired(
                f"Consentement Renault ID impossible (HTTP {response.status_code})"
            )
        return signature

    def _refresh_gigya(self) -> None:
        if not self._refresh_token:
            raise CloudAuthError("Aucune session Renault ID enregistrée")
        self._token_request(
            {
                "grant_type": "refresh_token",
                "refresh_token": self._refresh_token,
                "client_id": self._client_id,
            }
        )

    def refresh(self) -> None:
        """Force le renouvellement de la session Renault ID (preuve de concept)."""
        with self._lock:
            self._refresh_gigya()

    # -------------------------------------------------------------- Firebase
    def _exchange_firebase(self) -> None:
        if not self._raw_nonce:
            raise CloudAuthError("Nonce de connexion absent : reconnexion nécessaire")
        # Firebase vérifie que SHA-256(nonce brut) = nonce de l'id_token
        post_body = (
            f"id_token={self._gigya_id_token}&providerId={FIREBASE_PROVIDER}"
            f"&nonce={self._raw_nonce}"
        )
        body = {
            "postBody": post_body,
            "requestUri": "http://localhost",
            "returnIdpCredential": True,
            "returnSecureToken": True,
        }
        try:
            response = self._session.post(
                FIREBASE_VERIFY_ASSERTION,
                params={"key": self._firebase_api_key},
                json=body,
                headers=ANDROID_APP_HEADERS,
                timeout=TIMEOUT,
            )
        except requests.RequestException as err:
            raise CloudError(f"Firebase injoignable : {type(err).__name__}") from err

        if response.status_code != 200:
            message = (_json_or_empty(response).get("error") or {}).get("message", "")
            if response.status_code in (400, 401, 403):
                raise CloudAuthError(f"Firebase a refusé le jeton Renault ID : {message}")
            raise CloudError(f"Firebase : HTTP {response.status_code} {message}")

        payload = _json_or_empty(response)
        self._set_firebase_tokens(
            payload.get("idToken"), payload.get("refreshToken"), payload.get("expiresIn")
        )

    def _refresh_firebase(self) -> None:
        """Renouvelle le jeton Firebase (1 h) avec le refresh_token Firebase."""
        try:
            response = self._session.post(
                FIREBASE_SECURE_TOKEN,
                params={"key": self._firebase_api_key},
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": self._firebase_refresh_token,
                },
                headers=ANDROID_APP_HEADERS,
                timeout=TIMEOUT,
            )
        except requests.RequestException as err:
            raise CloudError(f"Firebase injoignable : {type(err).__name__}") from err

        if response.status_code != 200:
            message = (_json_or_empty(response).get("error") or {}).get("message", "")
            if response.status_code in (400, 401, 403):
                raise CloudAuthError(f"Session Firebase refusée : {message}")
            raise CloudError(f"Firebase : HTTP {response.status_code} {message}")

        payload = _json_or_empty(response)
        self._set_firebase_tokens(
            payload.get("id_token"), payload.get("refresh_token"), payload.get("expires_in")
        )

    def _set_firebase_tokens(
        self, token: str | None, refresh_token: str | None, expires_in: Any
    ) -> None:
        if not token:
            raise CloudError("Firebase n'a pas renvoyé de jeton")
        self._firebase_token = token
        self._firebase_expires_at = time.time() + float(expires_in or 3600)
        if refresh_token and refresh_token != self._firebase_refresh_token:
            self._firebase_refresh_token = refresh_token
            if self._on_firebase_refresh_token:
                self._on_firebase_refresh_token(refresh_token)

    def _ensure_tokens(self) -> None:
        now = time.time()
        if not self._firebase_token or now >= self._firebase_expires_at - TOKEN_MARGIN:
            if not self._firebase_refresh_token:
                raise CloudAuthError("Session Firebase absente : reconnexion nécessaire")
            self._refresh_firebase()
        # Jeton Renault ID seulement s'il doit accompagner les requêtes
        if self.gigya_header != GIGYA_HEADER_NONE and (
            not self._gigya_id_token or now >= self._gigya_expires_at - TOKEN_MARGIN
        ):
            self._refresh_gigya()

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._firebase_token}",
            "Accept": "application/json",
            **ANDROID_APP_HEADERS,
        }
        gigya = None
        if self.gigya_header == GIGYA_HEADER_ACCESS_TOKEN:
            gigya = self._gigya_access_token
        elif self.gigya_header == GIGYA_HEADER_ID_TOKEN:
            gigya = self._gigya_id_token
        if gigya:
            headers["x-gigya-id_token"] = gigya
        return headers

    # ------------------------------------------------------------------ REST
    def _request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        """Requête authentifiée ; un 401 provoque un seul renouvellement des jetons."""
        with self._lock:
            for attempt in range(2):
                self._ensure_tokens()
                try:
                    response = self._session.request(
                        method, url, headers=self._headers(), timeout=TIMEOUT, **kwargs
                    )
                except requests.RequestException as err:
                    raise CloudError(f"API Mobilize injoignable : {type(err).__name__}") from err
                if response.status_code in (401, 403) and attempt == 0:
                    # Jeton refusé : on renouvelle les deux sessions
                    self._firebase_token = None
                    self._gigya_id_token = None
                    continue
                if response.status_code in (401, 403):
                    raise CloudAuthError(
                        f"API Mobilize : accès refusé (HTTP {response.status_code})"
                    )
                if response.status_code >= 400:
                    raise CloudError(f"API Mobilize : HTTP {response.status_code}")
                return response
        raise CloudError("API Mobilize : échec de la requête")

    def get_charge_point_ids(self) -> list[str]:
        """Bornes rattachées au compte."""
        response = self._request("GET", f"{EGW_BASE}/v2/users/charge-points-ids")
        payload = _json_or_empty(response, default=[])
        if not isinstance(payload, list):
            raise CloudError("Réponse inattendue pour la liste des bornes")
        return [str(item) for item in payload]

    def get_charge_point(self, charge_point_id: str) -> dict[str, Any]:
        """Document Firestore de la borne, converti en dictionnaire Python."""
        response = self._request(
            "GET", FIRESTORE_DOC.format(charge_point_id=charge_point_id)
        )
        payload = _json_or_empty(response)
        fields = payload.get("fields")
        if not isinstance(fields, dict):
            raise CloudError("Document de la borne illisible")
        return {key: _firestore_value(value) for key, value in fields.items()}

    def get_charge_point_config(self, charge_point_id: str) -> dict[str, Any]:
        """Champ `chargePointConfig` (EcoModeDates, SmartCharge, SocMinLevel...)."""
        config = self.get_charge_point(charge_point_id).get("chargePointConfig")
        if not isinstance(config, dict):
            raise CloudError("chargePointConfig absent du document de la borne")
        return config

    def set_smart_charge(
        self, charge_point_id: str, value: bool, dates: str, soc_min_level: float
    ) -> bool:
        """Écrit le planning complet (il remplace l'existant)."""
        response = self._request(
            "POST",
            f"{EGW_BASE}/v2/charge-points/{charge_point_id}/SmartCharge",
            json={"value": value, "dates": dates, "socMinLevel": float(soc_min_level)},
        )
        # Réponse observée : "true" (chaîne JSON)
        return response.text.strip().strip('"').lower() == "true"

    def close(self) -> None:
        self._session.close()


_EMPTY = object()


def _json_or_empty(response: requests.Response, default: Any = _EMPTY) -> Any:
    """JSON de la réponse, ou `default` ({} par défaut) s'il est illisible."""
    try:
        return response.json()
    except ValueError:
        return {} if default is _EMPTY else default
