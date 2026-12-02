"""Config flow for Mobilize PowerBox integration."""
from __future__ import annotations

from collections.abc import Callable, Mapping
import logging
import secrets
from typing import Any

import voluptuous as vol
import requests
from urllib3.exceptions import InsecureRequestWarning

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.const import CONF_HOST, CONF_USERNAME, CONF_PASSWORD, CONF_NAME
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    DOMAIN,
    CONF_VERIFY_SSL,
    DEFAULT_NAME,
    DEFAULT_USERNAME,
    DEFAULT_VERIFY_SSL,
    ERROR_CANNOT_CONNECT,
    ERROR_INVALID_AUTH,
    ERROR_TIMEOUT,
    ERROR_UNKNOWN,
    TIMEOUT_AUTH,
    CONF_CLOUD_ALL,
    CONF_CLOUD_CHARGE_POINT_ID,
    CONF_CLOUD_KEYS,
    CONF_CLOUD_FIREBASE_REFRESH_TOKEN,
    CONF_CLOUD_REFRESH_TOKEN,
)
from .cloud_api import (
    CloudAuthError,
    CloudError,
    CloudInvalidCredentials,
    CloudLoginStepRequired,
    MobilizeCloudClient,
    build_authorize_url,
    effective_keys,
    extract_code,
    generate_nonce,
    generate_pkce,
    has_default_keys,
)

CONF_REDIRECT_URL = "redirect_url"
CONF_EMAIL = "email"
ERROR_CLOUD_AUTH = "cloud_auth"
ERROR_CLOUD_CONNECT = "cloud_connect"
ERROR_CLOUD_NO_CHARGE_POINT = "cloud_no_charge_point"
ERROR_CLOUD_INVALID_AUTH = "cloud_invalid_auth"
ERROR_CLOUD_STEP_REQUIRED = "cloud_step_required"

# Désactiver les avertissements SSL pour certificats auto-signés
requests.packages.urllib3.disable_warnings(InsecureRequestWarning)

_LOGGER = logging.getLogger(__name__)


async def validate_connection(hass: HomeAssistant, host: str, username: str, password: str, verify_ssl: bool):
    """Valide la connexion à la PowerBox."""
    
    def _test_connection():
        """Test de connexion (exécuté dans un executor)."""
        url = f"https://{host}/v1.0/auth"
        payload = {"username": username, "password": password}
        headers = {"Content-Type": "application/json"}
        
        try:
            response = requests.post(
                url, 
                json=payload, 
                headers=headers, 
                verify=verify_ssl,
                timeout=TIMEOUT_AUTH
            )
            
            if response.status_code == 200:
                data = response.json()
                if "id_token" in data:
                    return True, None, None
                return False, ERROR_UNKNOWN, "Token not found in response"
            elif response.status_code == 401:
                return False, ERROR_INVALID_AUTH, "Invalid credentials"
            else:
                return False, ERROR_UNKNOWN, f"HTTP {response.status_code}"
                
        except requests.exceptions.Timeout:
            return False, ERROR_TIMEOUT, "Connection timeout"
        except requests.exceptions.ConnectionError:
            return False, ERROR_CANNOT_CONNECT, "Cannot connect to PowerBox"
        except Exception as e:
            _LOGGER.exception("Unexpected error during connection test")
            return False, ERROR_UNKNOWN, str(e)
    
    # Exécuter le test dans un executor pour ne pas bloquer l'event loop
    success, error_code, message = await hass.async_add_executor_job(_test_connection)
    
    if not success:
        raise CannotConnect(error_code, message)
    
    return True


class CannotConnect(Exception):
    """Error to indicate we cannot connect."""
    
    def __init__(self, error_code: str, message: str):
        """Initialize the exception."""
        self.error_code = error_code
        self.message = message
        super().__init__(message)


def _secret_selector() -> TextSelector:
    return TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class MobilizeCloudSteps:
    """Étapes communes « Compte Mobilize » (config flow, options, réauthentification).

    La classe qui l'utilise fournit `self.hass`, `self._cloud_data` (clés et
    session cloud en cours) et `_async_cloud_finish(cloud_data)`.
    """

    _cloud_data: dict[str, Any]
    _pkce_verifier: str | None = None
    _oauth_state: str | None = None
    _raw_nonce: str | None = None
    _charge_point_ids: list[str]

    async def _async_cloud_finish(self, cloud_data: dict[str, Any]):
        raise NotImplementedError

    def _keys(self) -> tuple[str, str, str]:
        """Clés effectives : saisies par l'utilisateur, sinon celles de l'appli."""
        return effective_keys(*(self._cloud_data.get(key) for key in CONF_CLOUD_KEYS))

    async def async_step_cloud(self, user_input=None):
        """Ajout du compte Mobilize : choix de la méthode de connexion."""
        if not all(self._keys()):
            return await self.async_step_cloud_keys()
        return self.async_show_menu(
            step_id="cloud", menu_options=["cloud_login", "cloud_auth"]
        )

    async def async_step_cloud_login(self, user_input=None):
        """Connexion Renault ID par e-mail et mot de passe (non conservé)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            password = user_input[CONF_PASSWORD]
            result = await self._async_cloud_connect(
                lambda client: client.login_with_password(email, password), errors
            )
            if result is not None:
                return result

        schema = vol.Schema(
            {
                vol.Required(CONF_EMAIL): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
                ),
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(
                        type=TextSelectorType.PASSWORD, autocomplete="current-password"
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="cloud_login", data_schema=schema, errors=errors
        )

    async def _async_cloud_connect(
        self, login: Callable[[MobilizeCloudClient], None], errors: dict[str, str]
    ):
        """Connexion, puis suite du parcours ; None et `errors` remplis en cas d'échec."""
        try:
            tokens, ids = await self.hass.async_add_executor_job(self._cloud_login, login)
        except CloudInvalidCredentials:
            errors["base"] = ERROR_CLOUD_INVALID_AUTH
            return None
        except CloudLoginStepRequired as err:
            _LOGGER.warning("Connexion Renault ID incomplète : %s", err)
            errors["base"] = ERROR_CLOUD_STEP_REQUIRED
            return None
        except CloudAuthError as err:
            _LOGGER.warning("Connexion Renault ID refusée : %s", err)
            errors["base"] = ERROR_CLOUD_AUTH
            return None
        except CloudError as err:
            _LOGGER.warning("Cloud Mobilize injoignable : %s", err)
            errors["base"] = ERROR_CLOUD_CONNECT
            return None
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Erreur inattendue pendant la connexion Mobilize")
            errors["base"] = ERROR_UNKNOWN
            return None

        if not ids:
            errors["base"] = ERROR_CLOUD_NO_CHARGE_POINT
            return None
        self._cloud_data.update(tokens)
        self._charge_point_ids = ids
        current = self._cloud_data.get(CONF_CLOUD_CHARGE_POINT_ID)
        if len(ids) == 1 or current in ids:
            self._cloud_data[CONF_CLOUD_CHARGE_POINT_ID] = (
                current if current in ids else ids[0]
            )
            return await self._async_cloud_finish(self._cloud_data)
        return await self.async_step_cloud_charge_point()

    async def async_step_cloud_keys(self, user_input=None):
        """Clés de l'appli My PowerBox, pour remplacer celles de l'intégration."""
        defaults = has_default_keys()
        if user_input is not None:
            for key in CONF_CLOUD_KEYS:
                value = (user_input.get(key) or "").strip()
                if value:
                    self._cloud_data[key] = value
                else:
                    # Vide : on revient à la clé fournie par l'intégration
                    self._cloud_data.pop(key, None)
            return await self.async_step_cloud()

        marker = vol.Optional if defaults else vol.Required
        schema = vol.Schema(
            {
                marker(
                    key,
                    description={"suggested_value": self._cloud_data.get(key)},
                ): _secret_selector()
                for key in CONF_CLOUD_KEYS
            }
        )
        return self.async_show_form(step_id="cloud_keys", data_schema=schema)

    async def async_step_cloud_auth(self, user_input=None):
        """Connexion Renault ID : l'utilisateur colle l'URL powerbox:/?code=..."""
        errors: dict[str, str] = {}

        if user_input is not None and self._pkce_verifier:
            try:
                code = extract_code(user_input[CONF_REDIRECT_URL], self._oauth_state)
            except CloudAuthError:
                errors["base"] = ERROR_CLOUD_AUTH
            else:
                verifier, raw_nonce = self._pkce_verifier, self._raw_nonce
                result = await self._async_cloud_connect(
                    lambda client: client.exchange_code(code, verifier, raw_nonce), errors
                )
                if result is not None:
                    return result

        # Nouveau PKCE à chaque affichage : un code ne sert qu'une fois
        self._pkce_verifier, challenge = generate_pkce()
        self._oauth_state = secrets.token_urlsafe(16)
        self._raw_nonce, hashed_nonce = generate_nonce()
        gigya_api_key, client_id, _ = self._keys()
        auth_url = build_authorize_url(
            gigya_api_key,
            client_id,
            challenge,
            self._oauth_state,
            hashed_nonce,
        )
        return self.async_show_form(
            step_id="cloud_auth",
            data_schema=vol.Schema({vol.Required(CONF_REDIRECT_URL): str}),
            description_placeholders={"auth_url": auth_url},
            errors=errors,
        )

    async def async_step_cloud_charge_point(self, user_input=None):
        """Choix de la borne quand le compte en a plusieurs."""
        if user_input is not None:
            self._cloud_data[CONF_CLOUD_CHARGE_POINT_ID] = user_input[
                CONF_CLOUD_CHARGE_POINT_ID
            ]
            return await self._async_cloud_finish(self._cloud_data)
        schema = vol.Schema(
            {
                vol.Required(CONF_CLOUD_CHARGE_POINT_ID): SelectSelector(
                    SelectSelectorConfig(options=self._charge_point_ids)
                )
            }
        )
        return self.async_show_form(step_id="cloud_charge_point", data_schema=schema)

    def _cloud_login(
        self, login: Callable[[MobilizeCloudClient], None]
    ) -> tuple[dict[str, str], list[str]]:
        """Connexion puis liste des bornes (exécuté dans l'executor)."""
        client = MobilizeCloudClient(*self._keys())
        try:
            login(client)
            ids = client.get_charge_point_ids()
            if not client.refresh_token or not client.firebase_refresh_token:
                raise CloudAuthError("Session Renault ID ou Firebase incomplète")
            return {
                CONF_CLOUD_REFRESH_TOKEN: client.refresh_token,
                CONF_CLOUD_FIREBASE_REFRESH_TOKEN: client.firebase_refresh_token,
            }, ids
        finally:
            client.close()


class PowerBoxConfigFlow(MobilizeCloudSteps, config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Mobilize PowerBox Verso."""

    VERSION = 1
    CONNECTION_CLASS = config_entries.CONN_CLASS_LOCAL_POLL

    def __init__(self) -> None:
        """Initialisation."""
        self._data: dict[str, Any] = {}
        self._cloud_data: dict[str, Any] = {}
        self._charge_point_ids: list[str] = []

    async def async_step_user(self, user_input=None):
        """Handle the initial step."""
        errors = {}

        if user_input is not None:
            # Valider la connexion
            try:
                await validate_connection(
                    self.hass,
                    user_input[CONF_HOST],
                    user_input[CONF_USERNAME],
                    user_input[CONF_PASSWORD],
                    user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)
                )
                
                # Créer un identifiant unique basé sur l'host
                await self.async_set_unique_id(user_input[CONF_HOST])
                self._abort_if_unique_id_configured()
                
                # Compte Mobilize : étape optionnelle avant de créer l'entrée
                self._data = user_input
                return await self.async_step_cloud_choice()
                
            except CannotConnect as err:
                errors["base"] = err.error_code
                _LOGGER.error("Cannot connect to PowerBox: %s", err.message)
            except Exception as err:
                errors["base"] = ERROR_UNKNOWN
                _LOGGER.exception("Unexpected exception during configuration")

        # Afficher le formulaire
        data_schema = vol.Schema({
            vol.Required(CONF_HOST): str,
            vol.Optional(CONF_USERNAME, default=DEFAULT_USERNAME): str,
            vol.Required(CONF_PASSWORD): str,
            vol.Optional(CONF_NAME, default=DEFAULT_NAME): str,
            vol.Optional(CONF_VERIFY_SSL, default=DEFAULT_VERIFY_SSL): bool,
        })

        return self.async_show_form(
            step_id="user",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={
                "host_example": "192.168.0.40",
            }
        )

    async def async_step_cloud_choice(self, user_input=None):
        """Menu : terminer, ou ajouter le compte Mobilize (optionnel)."""
        return self.async_show_menu(
            step_id="cloud_choice", menu_options=["finish", "cloud"]
        )

    async def async_step_finish(self, user_input=None):
        """Crée l'entrée sans compte Mobilize (comme avant)."""
        return self.async_create_entry(
            title=self._data.get(CONF_NAME, DEFAULT_NAME), data=self._data
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]):
        """Session Renault ID expirée : nouvelle connexion avec les mêmes clés."""
        self._cloud_data = {
            key: entry_data[key] for key in CONF_CLOUD_ALL if key in entry_data
        }
        return await self.async_step_cloud()

    async def _async_cloud_finish(self, cloud_data: dict[str, Any]):
        if self.source == config_entries.SOURCE_REAUTH:
            entry = self._get_reauth_entry()
            return self.async_update_reload_and_abort(
                entry, data={**entry.data, **cloud_data}
            )
        return self.async_create_entry(
            title=self._data.get(CONF_NAME, DEFAULT_NAME),
            data={**self._data, **cloud_data},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Get the options flow for this handler."""
        # HA renseigne lui-même self.config_entry (2024.11+)
        return PowerBoxOptionsFlow()


class PowerBoxOptionsFlow(MobilizeCloudSteps, config_entries.OptionsFlow):
    """Handle options flow for PowerBox."""

    def __init__(self) -> None:
        """Initialisation."""
        self._cloud_data: dict[str, Any] = {}
        self._charge_point_ids: list[str] = []

    async def async_step_init(self, user_input=None):
        """Menu : identifiants de la borne ou compte Mobilize."""
        menu = ["credentials", "cloud", "cloud_keys"]
        if self.config_entry.data.get(CONF_CLOUD_REFRESH_TOKEN):
            menu.append("cloud_remove")
        # Clés déjà saisies proposées par défaut
        self._cloud_data = {
            key: self.config_entry.data[key]
            for key in CONF_CLOUD_ALL
            if key in self.config_entry.data and key != CONF_CLOUD_REFRESH_TOKEN
        }
        return self.async_show_menu(step_id="init", menu_options=menu)

    async def _async_cloud_finish(self, cloud_data: dict[str, Any]):
        # Les clés retirées du formulaire reviennent à celles de l'intégration
        data = {
            key: value
            for key, value in self.config_entry.data.items()
            if key not in CONF_CLOUD_KEYS
        }
        self.hass.config_entries.async_update_entry(
            self.config_entry, data={**data, **cloud_data}
        )
        return self.async_create_entry(title="", data={})

    async def async_step_cloud_remove(self, user_input=None):
        """Retire le compte Mobilize : l'entrée redevient purement locale."""
        if user_input is not None:
            data = {
                key: value
                for key, value in self.config_entry.data.items()
                if key not in CONF_CLOUD_ALL
            }
            self.hass.config_entries.async_update_entry(self.config_entry, data=data)
            return self.async_create_entry(title="", data={})
        return self.async_show_form(step_id="cloud_remove", data_schema=vol.Schema({}))

    async def async_step_credentials(self, user_input=None):
        """Modifie les identifiants de connexion."""
        errors = {}
        data = self.config_entry.data

        if user_input is not None:
            # Mot de passe laissé vide : on garde l'actuel
            if not user_input.get(CONF_PASSWORD):
                user_input[CONF_PASSWORD] = data[CONF_PASSWORD]
            try:
                await validate_connection(
                    self.hass,
                    data[CONF_HOST],
                    user_input[CONF_USERNAME],
                    user_input[CONF_PASSWORD],
                    user_input[CONF_VERIFY_SSL],
                )
                # Le setup lit entry.data : on y écrit les nouveaux identifiants,
                # l'update listener recharge ensuite l'intégration
                self.hass.config_entries.async_update_entry(
                    self.config_entry, data={**data, **user_input}
                )
                return self.async_create_entry(title="", data={})

            except CannotConnect as err:
                errors["base"] = err.error_code
                _LOGGER.error("Cannot connect to PowerBox: %s", err.message)
            except Exception:
                errors["base"] = ERROR_UNKNOWN
                _LOGGER.exception("Unexpected exception during options update")

        options_schema = vol.Schema({
            vol.Required(
                CONF_USERNAME,
                default=data.get(CONF_USERNAME, DEFAULT_USERNAME)
            ): str,
            vol.Optional(CONF_PASSWORD): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            ),
            vol.Optional(
                CONF_VERIFY_SSL,
                default=data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)
            ): bool,
        })

        return self.async_show_form(
            step_id="credentials",
            data_schema=options_schema,
            errors=errors,
        )
