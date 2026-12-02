"""Preuve de concept : planning de charge PowerBox via le cloud Mobilize.

À lancer en local avec SON compte. Utilise le même code que l'intégration
(custom_components/mobilize_powerbox/cloud_api.py et schedule.py), sans Home Assistant.
Dépendances : Python 3.11+, requests, tzdata (Windows).

Les clés de l'appli et les jetons sont stockés dans un fichier local, hors du dépôt
(par défaut ~/.mobilize_powerbox_cloud.json). Le script n'affiche jamais de jeton.

Étapes :
  python scripts/cloud_poc.py init            # saisir les 3 clés de l'appli (si non fournies)
  python scripts/cloud_poc.py login           # option (a) : copier-coller de powerbox:/?code=...
  python scripts/cloud_poc.py login-password  # option (b) : e-mail + mot de passe, sans navigateur
  python scripts/cloud_poc.py read            # lit le planning + questions (b) et (c)
  python scripts/cloud_poc.py rewrite         # réécrit EXACTEMENT la valeur lue, puis relit

Aucune commande n'écrit un planning différent de celui lu.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import getpass
import importlib.util
import json
from pathlib import Path
import secrets
import sys
from urllib.parse import parse_qs, urljoin, urlparse

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "custom_components" / "mobilize_powerbox"
DEFAULT_STATE = Path.home() / ".mobilize_powerbox_cloud.json"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, PACKAGE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


cloud_api = _load("cloud_api")
schedule = _load("schedule")


# ---------------------------------------------------------------- état local
def load_state(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(path: Path, state: dict) -> None:
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


KEY_NAMES = ("gigya_api_key", "oidc_client_id", "firebase_api_key")


def keys(state: dict) -> tuple[str, str, str]:
    """Clés saisies avec `init`, sinon celles fournies par l'intégration."""
    return cloud_api.effective_keys(*(state.get(k) for k in KEY_NAMES))


def require_keys(state: dict) -> None:
    missing = [name for name, value in zip(KEY_NAMES, keys(state)) if not value]
    if missing:
        sys.exit(f"Clés manquantes ({', '.join(missing)}) : lance d'abord `init`.")


def make_client(state: dict, path: Path, gigya_header: str | None = None):
    def _persist(key: str):
        def _save(token: str) -> None:
            state[key] = token
            save_state(path, state)

        return _save

    return cloud_api.MobilizeCloudClient(
        *keys(state),
        state.get("refresh_token"),
        on_refresh_token=_persist("refresh_token"),
        firebase_refresh_token=state.get("firebase_refresh_token"),
        on_firebase_refresh_token=_persist("firebase_refresh_token"),
        gigya_header=gigya_header or cloud_api.GIGYA_HEADER_ACCESS_TOKEN,
    )


def _ts(value) -> str:
    if not value:
        return "?"
    return datetime.fromtimestamp(int(value), tz=timezone.utc).isoformat()


def report_session(client, state: dict, path: Path, label: str) -> None:
    """Affiche les dates (non secrètes) de la session : réponse à la question (b)."""
    claims = cloud_api.jwt_claims(client.gigya_id_token)
    print(f"  [{label}] clés de la réponse /token : {client.last_token_response_keys}")
    print(f"  [{label}] id_token Gigya : auth_time={_ts(claims.get('auth_time'))} "
          f"iat={_ts(claims.get('iat'))} exp={_ts(claims.get('exp'))}")
    print(f"  [{label}] refresh_token renouvelé (rotation) : {client.refresh_token_rotated}")
    refresh_claims = cloud_api.jwt_claims(client.refresh_token)
    if refresh_claims:
        print(f"  [{label}] refresh_token (JWT) : iat={_ts(refresh_claims.get('iat'))} "
              f"exp={_ts(refresh_claims.get('exp'))}")
    else:
        print(f"  [{label}] refresh_token opaque (pas de date d'expiration lisible)")
    history = state.setdefault("session_history", [])
    history.append({
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "event": label,
        "auth_time": claims.get("auth_time"),
        "rotated": client.refresh_token_rotated,
    })
    save_state(path, state)


# ------------------------------------------------------------------ commandes
def cmd_init(args) -> None:
    state = load_state(args.state)
    if cloud_api.has_default_keys():
        print("L'intégration fournit déjà les clés : ne saisis que celles à remplacer.")
    print("Saisis les clés de l'appli My PowerBox (vues dans la capture). Entrée = garder.")
    for key, label in (
        ("gigya_api_key", "Clé API Gigya (dans l'URL /oidc/op/v1.0/<clé>/)"),
        ("oidc_client_id", "client_id OIDC (paramètre de /authorize)"),
        ("firebase_api_key", "Clé API Firebase (paramètre key= de verifyAssertion)"),
    ):
        current = " [déjà renseignée]" if state.get(key) else ""
        value = input(f"{label}{current} : ").strip()
        if value:
            state[key] = value
    save_state(args.state, state)
    print(f"Enregistré dans {args.state}")


def _finish_login(client, state: dict, path: Path) -> None:
    state["refresh_token"] = client.refresh_token
    state.setdefault("first_login_at", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    state["last_login_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    save_state(path, state)
    print("Connexion Renault ID OK, refresh_token enregistré localement.")
    report_session(client, state, path, "login")


def cmd_login(args) -> None:
    state = load_state(args.state)
    require_keys(state)
    verifier, challenge = cloud_api.generate_pkce()
    state_param = secrets.token_urlsafe(16)
    raw_nonce, nonce = cloud_api.generate_nonce()
    url = cloud_api.build_authorize_url(
        keys(state)[0], keys(state)[1], challenge, state_param, nonce
    )
    print("1. Ouvre cette URL dans ton navigateur (de préférence avec les outils de")
    print("   développement ouverts, onglet Réseau, « Conserver le journal ») :\n")
    print(url, "\n")
    print("2. Connecte-toi. La page finit sur une redirection vers powerbox:/?code=... qui")
    print("   échoue. Copie cette URL (barre d'adresse, ou en-tête Location de la dernière")
    print("   requête authorize/continue dans l'onglet Réseau).")
    pasted = input("\nColle l'URL powerbox:/?code=... : ")
    code = cloud_api.extract_code(pasted, state_param)
    client = make_client(state, args.state)
    client.exchange_code(code, verifier, raw_nonce)
    state["raw_nonce"] = raw_nonce
    _finish_login(client, state, args.state)
    print("\n=> Option (a) copier-coller : OK")


def cmd_login_start(args) -> None:
    """Variante en deux temps : affiche l'URL et garde le PKCE en attente."""
    state = load_state(args.state)
    require_keys(state)
    verifier, challenge = cloud_api.generate_pkce()
    state_param = secrets.token_urlsafe(16)
    raw_nonce, nonce = cloud_api.generate_nonce()
    state["pending_login"] = {"verifier": verifier, "state": state_param, "nonce": raw_nonce}
    save_state(args.state, state)
    print(cloud_api.build_authorize_url(keys(state)[0], keys(state)[1], challenge, state_param, nonce))


def cmd_login_finish(args) -> None:
    """Termine la connexion avec l'URL powerbox:/?code=... capturée."""
    state = load_state(args.state)
    pending = state.pop("pending_login", None)
    if not pending:
        sys.exit("Aucune connexion en attente : lance `login-start`.")
    code = cloud_api.extract_code(args.redirect_url, pending["state"])
    client = make_client(state, args.state)
    client.exchange_code(code, pending["verifier"], pending.get("nonce"))
    state["raw_nonce"] = pending.get("nonce")
    _finish_login(client, state, args.state)
    print("\n=> Option (a) connexion par navigateur : OK")


def _location(response) -> str | None:
    location = response.headers.get("Location")
    return urljoin(response.url, location) if location and not location.startswith("powerbox:") else location


def cmd_login_password(args) -> None:
    """Option (b), expérimentale : accounts.login puis authorize/continue."""
    state = load_state(args.state)
    require_keys(state)
    email = input("E-mail Renault ID : ").strip()
    password = getpass.getpass("Mot de passe (non affiché, non enregistré) : ")

    client = make_client(state, args.state)
    http = client._session  # même session (cookies Gigya)
    response = http.post(
        f"{cloud_api.GIGYA_ACCOUNTS_BASE}/accounts.login",
        data={"apiKey": keys(state)[0], "loginID": email, "password": password},
        timeout=cloud_api.TIMEOUT,
    )
    payload = response.json()
    if payload.get("errorCode") != 0:
        sys.exit(f"accounts.login refusé : errorCode={payload.get('errorCode')} "
                 f"{payload.get('errorMessage')} {payload.get('errorDetails', '')}")
    login_token = (payload.get("sessionInfo") or {}).get("cookieValue")
    if not login_token:
        sys.exit("accounts.login : pas de login_token dans la réponse")
    print("accounts.login OK (login_token obtenu, non affiché).")

    verifier, challenge = cloud_api.generate_pkce()
    state_param = secrets.token_urlsafe(16)
    raw_nonce, nonce = cloud_api.generate_nonce()
    url = cloud_api.build_authorize_url(
        keys(state)[0], keys(state)[1], challenge, state_param, nonce
    )
    oidc_base = cloud_api.GIGYA_OIDC_BASE.format(api_key=keys(state)[0])
    response = http.get(url, allow_redirects=False, timeout=cloud_api.TIMEOUT)
    continued = False
    code = None
    for _ in range(10):
        location = _location(response)
        parsed = urlparse(location or "")
        print(f"  HTTP {response.status_code} -> {parsed.scheme}://{parsed.netloc}{parsed.path}")
        if not location:
            break
        if location.startswith("powerbox:"):
            code = cloud_api.extract_code(location, state_param)
            break
        context = (parse_qs(parsed.query).get("context") or [None])[0]
        if context and not continued:
            continued = True
            response = http.get(
                f"{oidc_base}/authorize/continue",
                params={"context": context, "login_token": login_token},
                allow_redirects=False,
                timeout=cloud_api.TIMEOUT,
            )
        else:
            response = http.get(location, allow_redirects=False, timeout=cloud_api.TIMEOUT)

    if not code:
        sys.exit("=> Option (b) : pas de code obtenu (consentement ou étape navigateur "
                 "requise). Utilise `login` (option a).")
    client.exchange_code(code, verifier, raw_nonce)
    state["raw_nonce"] = raw_nonce
    _finish_login(client, state, args.state)
    print("\n=> Option (b) connexion sans navigateur : OK")


def _read_config(client, state: dict, path: Path) -> tuple[str, dict]:
    ids = client.get_charge_point_ids()
    print(f"Bornes du compte : {ids}")
    if not ids:
        sys.exit("Aucune borne sur ce compte.")
    cp_id = state.get("charge_point_id") if state.get("charge_point_id") in ids else ids[0]
    state["charge_point_id"] = cp_id
    save_state(path, state)
    config = client.get_charge_point_config(cp_id)
    return cp_id, config


def _print_schedule(config: dict) -> None:
    dates = config.get("EcoModeDates")
    today = datetime.now().date()
    print(f"  SmartCharge   : {config.get('SmartCharge')!r}")
    print(f"  SocMinLevel   : {config.get('SocMinLevel')!r}")
    print(f"  EcoModeDates  : {dates!r}")
    print(f"  plages UTC    : {schedule.utc_slots(dates)}")
    print(f"  plages Paris  : {schedule.cloud_dates_to_local(dates, today)} (décalage du jour)")


def cmd_read(args) -> None:
    state = load_state(args.state)
    require_keys(state)
    if not state.get("refresh_token"):
        sys.exit("Pas de session : lance `login` d'abord.")
    client = make_client(state, args.state)

    print("== Question (b) : renouvellement de la session Renault ID")
    client.refresh()
    report_session(client, state, args.state, "refresh")
    print(f"  première connexion : {state.get('first_login_at')}")
    print("  Relance `read` dans quelques jours : si auth_time ne bouge pas mais que le")
    print("  refresh marche encore après 30 jours, la fenêtre est glissante.")

    print("\n== Lecture du planning (Firestore)")
    cp_id, config = _read_config(client, state, args.state)
    print(f"  borne : {cp_id}")
    _print_schedule(config)

    print("\n== Question (c) : en-tête x-gigya-id_token obligatoire ?")
    for header in (cloud_api.GIGYA_HEADER_ACCESS_TOKEN, cloud_api.GIGYA_HEADER_ID_TOKEN,
                   cloud_api.GIGYA_HEADER_NONE):
        probe = make_client(state, args.state, gigya_header=header)
        try:
            probe.get_charge_point_ids()
            print(f"  x-gigya-id_token={header:<12} : GET charge-points-ids OK")
        except cloud_api.CloudError as err:
            print(f"  x-gigya-id_token={header:<12} : ÉCHEC ({err})")
        finally:
            probe.close()


def cmd_rewrite(args) -> None:
    state = load_state(args.state)
    require_keys(state)
    client = make_client(state, args.state, gigya_header=args.gigya_header)
    print(f"En-tête x-gigya-id_token : {args.gigya_header}")
    cp_id, before = _read_config(client, state, args.state)
    print("Planning actuel :")
    _print_schedule(before)

    dates = before.get("EcoModeDates")
    if not dates:
        sys.exit("EcoModeDates vide : rien à réécrire.")
    value = str(before.get("SmartCharge")).lower() == "true"
    soc = float(before.get("SocMinLevel") or 0)
    body = {"value": value, "dates": dates, "socMinLevel": soc}
    print(f"\nCorps qui sera envoyé (identique à la valeur lue) : {json.dumps(body)}")
    if input("Taper « oui » pour envoyer cette écriture identique : ").strip().lower() != "oui":
        sys.exit("Annulé, rien n'a été écrit.")

    ok = client.set_smart_charge(cp_id, value, dates, soc)
    print(f"Réponse SmartCharge : {ok}")
    after = client.get_charge_point_config(cp_id)
    print("Planning relu :")
    _print_schedule(after)
    same = (
        after.get("EcoModeDates") == dates
        and str(after.get("SmartCharge")).lower() == str(value).lower()
    )
    print("\n=> Écriture idempotente confirmée" if same else
          "\n=> ÉCART entre la valeur écrite et la valeur relue (Firestore peut avoir un "
          "léger délai : relance `read` dans une minute)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE,
                        help=f"fichier local des clés et jetons (défaut : {DEFAULT_STATE})")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, func in (("init", cmd_init), ("login", cmd_login),
                       ("login-password", cmd_login_password),
                       ("read", cmd_read), ("rewrite", cmd_rewrite)):
        sub_parser = sub.add_parser(name)
        sub_parser.set_defaults(func=func)
        if name == "rewrite":
            sub_parser.add_argument(
                "--gigya-header",
                choices=[cloud_api.GIGYA_HEADER_ACCESS_TOKEN, cloud_api.GIGYA_HEADER_ID_TOKEN,
                         cloud_api.GIGYA_HEADER_NONE],
                default=cloud_api.GIGYA_HEADER_ACCESS_TOKEN,
            )
    sub.add_parser("login-start").set_defaults(func=cmd_login_start)
    finish = sub.add_parser("login-finish")
    finish.add_argument("redirect_url")
    finish.set_defaults(func=cmd_login_finish)
    args = parser.parse_args()
    try:
        args.func(args)
    except cloud_api.CloudError as err:
        sys.exit(f"Erreur cloud : {err}")


if __name__ == "__main__":
    main()
