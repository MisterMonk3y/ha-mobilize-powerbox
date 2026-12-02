"""DataUpdateCoordinators pour Mobilize PowerBox."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import logging
import threading
import time
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

_LOGGER = logging.getLogger(__name__)

# Intervalles de mise à jour selon les recommandations HA
SCAN_INTERVAL_REALTIME = timedelta(seconds=30)  # Mesures temps réel - augmenté pour réduire la charge
SCAN_INTERVAL_CONFIG = timedelta(minutes=10)  # Configuration - augmenté pour stabilité
SCAN_INTERVAL_REALTIME_ERROR = timedelta(minutes=2)  # Intervalle après erreur (backoff)
SCAN_INTERVAL_STATUS = timedelta(seconds=60)  # État de la borne et santé système
# Au-delà, les dernières valeurs connues ne sont plus servies : les entités passent
# indisponibles (sinon une API figée affiche des valeurs fausses pendant des jours)
STALE_DATA_MAX_AGE = 300  # secondes
STALE_CONFIG_MAX_AGE = 1800  # secondes

METER_VIRTUAL = "EVPLCCom-Virtual-Meter"
METER_POWER_BOARD = "Power Board Meter"
# Compteur du foyer : TiC (Linky) ou pince ampèremétrique en mode SiteConsumption
HOUSEHOLD_METERS = ("TiC", "SiteConsumptionMeter")
# Hors charge, le compteur virtuel garde ses dernières valeurs : au-delà de cet écart
# avec le Power Board Meter (même horloge), on considère ses valeurs comme figées
VIRTUAL_METER_MAX_AGE_MS = 120_000


def _is_fresh(last_success: float | None, max_age: float) -> bool:
    """Indique si les dernières données réussies peuvent encore être servies."""
    return last_success is not None and time.monotonic() - last_success < max_age


@dataclass
class PowerBoxData:
    """Class to hold PowerBox data."""

    meters_parsed: dict
    configs: dict | None = None
    status: dict | None = None


class PowerBoxAPIClient:
    """Client API pour la PowerBox."""

    def __init__(self, base_url: str, username: str, password: str, verify_ssl: bool):
        """Initialisation du client API."""
        self.base_url = base_url
        self.username = username
        self.password = password
        self.verify_ssl = verify_ssl
        self._token = None
        self._session = None
        self._consecutive_errors = 0
        self._last_error_time = None
        # Les coordinateurs tournent en parallèle dans l'executor : on sérialise
        # les requêtes pour qu'elles partagent la même connexion et le même token
        self._lock = threading.Lock()

    def _get_session(self):
        """Récupère ou crée une session HTTP."""
        if self._session is None:
            self._session = requests.Session()
            self._session.headers.update({"User-Agent": "HomeAssistant/MobilizePowerBox"})
            # Une seule connexion keep-alive pour tous les endpoints : la borne la
            # ferme après ~30 s d'inactivité, une requête GET peut alors tomber sur
            # le socket en cours de fermeture, d'où une nouvelle tentative
            retry = Retry(
                total=1,
                connect=1,
                read=1,
                status=0,
                allowed_methods=frozenset({"GET"}),
                backoff_factor=0,
            )
            adapter = HTTPAdapter(max_retries=retry, pool_connections=1, pool_maxsize=1)
            self._session.mount("https://", adapter)
        return self._session

    def _get_auth_token(self):
        """Récupère le token d'authentification avec mécanisme de retry."""
        url = f"{self.base_url}/auth"
        payload = {"username": self.username, "password": self.password}
        headers = {"Content-Type": "application/json"}
        
        max_retries = 3
        retry_delay = 3  # Augmenté à 3 secondes
        
        for attempt in range(max_retries):
            try:
                session = self._get_session()
                _LOGGER.debug(f"Tentative d'authentification {attempt + 1}/{max_retries}")
                
                response = session.post(
                    url, 
                    json=payload, 
                    headers=headers, 
                    verify=self.verify_ssl,
                    timeout=20  # Augmenté à 20 secondes pour bornes instables
                )
                response.raise_for_status()
                token = response.json().get("id_token")
                if token:
                    _LOGGER.debug("Authentification réussie")
                    self._consecutive_errors = 0  # Réinitialiser le compteur d'erreurs
                    return token
                else:
                    _LOGGER.error("Pas de token dans la réponse")
                    raise UpdateFailed("Pas de token dans la réponse d'authentification")
                    
            except requests.exceptions.HTTPError as err:
                if err.response and err.response.status_code == 503:
                    _LOGGER.warning("PowerBox temporairement indisponible (503)")
                    self._consecutive_errors += 1
                    raise UpdateFailed("PowerBox temporairement indisponible") from err
                _LOGGER.error(f"Erreur HTTP lors de l'authentification: {err}")
                self._consecutive_errors += 1
                raise UpdateFailed(f"Erreur HTTP: {err}") from err
                
            except (requests.exceptions.ConnectionError, ConnectionResetError, requests.exceptions.Timeout) as err:
                _LOGGER.warning(f"Erreur de connexion (tentative {attempt + 1}/{max_retries}): {err}")
                
                # Réinitialiser la session en cas d'erreur de connexion
                if self._session:
                    try:
                        self._session.close()
                    except Exception:
                        pass
                    self._session = None
                
                if attempt < max_retries - 1:
                    wait_time = retry_delay * (attempt + 1)  # Backoff progressif
                    _LOGGER.debug(f"Attente de {wait_time}s avant nouvelle tentative")
                    time.sleep(wait_time)
                    continue
                else:
                    _LOGGER.error(f"Échec de l'authentification après {max_retries} tentatives")
                    self._consecutive_errors += 1
                    self._last_error_time = time.time()
                    raise UpdateFailed(f"PowerBox inaccessible après {max_retries} tentatives: {err}") from err
                    
            except requests.exceptions.RequestException as err:
                _LOGGER.error(f"Erreur lors de l'authentification: {err}")
                self._consecutive_errors += 1
                raise UpdateFailed(f"Erreur d'authentification: {err}") from err

    def fetch_data(self, endpoint: str):
        """Récupère les données depuis un endpoint avec gestion d'erreurs améliorée."""
        with self._lock:
            return self._fetch_data(endpoint)

    def _fetch_data(self, endpoint: str):
        if not self._token:
            self._token = self._get_auth_token()
        
        url = f"{self.base_url}/{endpoint}"
        headers = {
            "accept": "application/json",
            "authorization": f"Bearer {self._token}",
        }
        
        max_retries = 2
        retry_delay = 2
        
        for attempt in range(max_retries):
            try:
                session = self._get_session()
                response = session.get(url, headers=headers, verify=self.verify_ssl, timeout=20)
                
                if response.status_code == 401:
                    # Token expiré, réessayer avec un nouveau token
                    _LOGGER.debug("Token expiré, récupération d'un nouveau token")
                    self._token = self._get_auth_token()
                    headers["authorization"] = f"Bearer {self._token}"
                    response = session.get(url, headers=headers, verify=self.verify_ssl, timeout=20)
                
                response.raise_for_status()
                self._consecutive_errors = 0  # Réinitialiser le compteur d'erreurs
                return response.json()
                
            except requests.exceptions.HTTPError as err:
                if err.response and err.response.status_code == 503:
                    _LOGGER.warning(f"PowerBox temporairement indisponible pour {endpoint} (503)")
                    self._consecutive_errors += 1
                    raise UpdateFailed("PowerBox temporairement indisponible") from err
                _LOGGER.error(f"Erreur HTTP lors de la récupération de {endpoint}: {err}")
                self._consecutive_errors += 1
                raise UpdateFailed(f"Erreur HTTP: {err}") from err
                
            except (requests.exceptions.ConnectionError, ConnectionResetError, requests.exceptions.Timeout) as err:
                _LOGGER.warning(f"Erreur de connexion sur {endpoint} (tentative {attempt + 1}/{max_retries}): {err}")
                
                # Réinitialiser la session ; le token reste valide (un nouveau login
                # déconnecterait l'interface web), un 401 le renouvellera si besoin
                if self._session:
                    try:
                        self._session.close()
                    except Exception:
                        pass
                    self._session = None

                if attempt < max_retries - 1:
                    wait_time = retry_delay * (attempt + 1)
                    _LOGGER.debug(f"Attente de {wait_time}s avant nouvelle tentative")
                    time.sleep(wait_time)
                    continue
                else:
                    _LOGGER.error(f"Échec de la récupération de {endpoint} après {max_retries} tentatives")
                    self._consecutive_errors += 1
                    self._last_error_time = time.time()
                    raise UpdateFailed(f"PowerBox inaccessible pour {endpoint} après {max_retries} tentatives") from err
                    
            except requests.exceptions.RequestException as err:
                _LOGGER.error(f"Erreur lors de la récupération de {endpoint}: {err}")
                self._consecutive_errors += 1
                raise UpdateFailed(f"Erreur de connexion: {err}") from err
        
        raise UpdateFailed(f"Échec de la récupération de {endpoint}")
    
    def close(self):
        """Ferme proprement la session HTTP."""
        if self._session:
            try:
                self._session.close()
            except Exception as err:
                _LOGGER.debug(f"Erreur lors de la fermeture de la session: {err}")
            finally:
                self._session = None
        self._token = None
    
    def is_having_issues(self):
        """Vérifie si la PowerBox rencontre des problèmes répétés."""
        return self._consecutive_errors >= 3
    
    def get_consecutive_errors(self):
        """Retourne le nombre d'erreurs consécutives."""
        return self._consecutive_errors


class PowerBoxRealtimeCoordinator(DataUpdateCoordinator):
    """Coordinateur pour les mesures temps réel (10s)."""

    data: PowerBoxData

    def __init__(
        self,
        hass: HomeAssistant,
        api_client: PowerBoxAPIClient,
        config_entry: ConfigEntry | None = None,
    ) -> None:
        """Initialisation du coordinateur temps réel."""
        self.api_client = api_client
        self._last_successful_data = None
        self._last_success: float | None = None
        self._error_count = 0
        
        # Initialiser DataUpdateCoordinator
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name="Mobilize PowerBox Realtime",
            update_method=self.async_update_data,
            update_interval=SCAN_INTERVAL_REALTIME,
        )

    async def async_update_data(self) -> PowerBoxData:
        """Récupère les mesures temps réel."""
        _LOGGER.debug("[Realtime] Starting data update")
        
        # Ajuster l'intervalle si la PowerBox a des problèmes
        error_count = await self.hass.async_add_executor_job(
            self.api_client.get_consecutive_errors
        )
        
        if error_count >= 3:
            # Ralentir les mises à jour en cas de problèmes répétés
            new_interval = SCAN_INTERVAL_REALTIME_ERROR
            if self.update_interval != new_interval:
                _LOGGER.warning(
                    "[Realtime] PowerBox instable (%d erreurs), intervalle augmenté à %s",
                    error_count,
                    new_interval
                )
                self.update_interval = new_interval
        else:
            # Revenir à l'intervalle normal si tout va bien
            if self.update_interval != SCAN_INTERVAL_REALTIME:
                _LOGGER.info("[Realtime] PowerBox stable, intervalle normal rétabli")
                self.update_interval = SCAN_INTERVAL_REALTIME
        
        try:
            meters = await self.hass.async_add_executor_job(
                self.api_client.fetch_data, "meters"
            )
            
            # Parser les compteurs pour un accès plus facile
            meters_parsed = {}
            for meter in meters:
                model = meter.get("Model", "")
                values_dict = {}
                for value in meter.get("Values", []):
                    values_dict[value["Name"]] = {
                        "value": value["Value"],
                        "timestamp": value.get("Timestamp", 0)
                    }
                meters_parsed[model] = {
                    "connected": meter.get("Connected") == "true",
                    "id": meter.get("ID"),
                    "manufacturer": meter.get("Manufacturer"),
                    "serial": meter.get("Serial"),
                    "values": values_dict
                }
            
            _LOGGER.debug("[Realtime] Successfully fetched data for %d meters", len(meters_parsed))
            
            # Sauvegarder les données réussies
            result = PowerBoxData(meters_parsed=meters_parsed)
            self._last_successful_data = result
            self._last_success = time.monotonic()
            self._error_count = 0
            
            return result
            
        except UpdateFailed as err:
            self._error_count += 1
            
            # Si on a des données précédentes, on les garde
            if _is_fresh(self._last_success, STALE_DATA_MAX_AGE):
                _LOGGER.warning(
                    "[Realtime] Erreur de mise à jour (erreur #%d), conservation des dernières valeurs: %s",
                    self._error_count,
                    err
                )
                # Retourner les dernières données connues au lieu de lever une erreur
                return self._last_successful_data
            else:
                _LOGGER.error("[Realtime] Failed to update data (no recent data): %s", err)
                raise
                
        except Exception as err:
            self._error_count += 1
            _LOGGER.error("[Realtime] Unexpected error: %s", err)
            
            # Si on a des données précédentes, on les garde
            if _is_fresh(self._last_success, STALE_DATA_MAX_AGE):
                return self._last_successful_data
            raise UpdateFailed(f"Erreur lors de la mise à jour des mesures: {err}") from err

    def get_meter_value(self, meter_model: str, value_name: str):
        """Récupère une valeur spécifique d'un compteur."""
        if not self.data or not self.data.meters_parsed:
            return None
        
        meter = self.data.meters_parsed.get(meter_model)
        if not meter or not meter.get("connected"):
            return None
        
        value_data = meter.get("values", {}).get(value_name)
        if value_data:
            return value_data.get("value")
        return None

    def _get_meter_entry(self, meter_model: str, value_name: str) -> dict | None:
        if not self.data or not self.data.meters_parsed:
            return None
        meter = self.data.meters_parsed.get(meter_model)
        if not meter or not meter.get("connected"):
            return None
        return meter.get("values", {}).get(value_name)

    def get_live_charge_value(self, value_name: str):
        """Valeur de charge du compteur virtuel, ou du Power Board Meter si elle est figée."""
        virtual = self._get_meter_entry(METER_VIRTUAL, value_name)
        board = self._get_meter_entry(METER_POWER_BOARD, value_name)
        if virtual and board:
            age = (board.get("timestamp") or 0) - (virtual.get("timestamp") or 0)
            return board["value"] if age > VIRTUAL_METER_MAX_AGE_MS else virtual["value"]
        if virtual:
            return virtual["value"]
        if board:
            return board["value"]
        return None

    def get_household_meter_model(self) -> str | None:
        """Retourne le compteur foyer disponible (TiC ou SiteConsumptionMeter)."""
        if not self.data or not self.data.meters_parsed:
            return None
        for model in HOUSEHOLD_METERS:
            meter = self.data.meters_parsed.get(model)
            if meter and meter.get("connected"):
                return model
        return None

    def get_household_value(self, value_name: str):
        """Récupère une valeur du compteur foyer."""
        model = self.get_household_meter_model()
        return self.get_meter_value(model, value_name) if model else None

    def get_household_apparent_power(self):
        """Puissance apparente du foyer.

        SiteConsumptionMeter laisse le total à 0 et ne renseigne que les phases :
        on additionne alors les phases.
        """
        total = self.get_household_value("ApparentPower_VA")
        phases = [
            self.get_household_value(f"ApparentPower_Phase{phase}_VA") for phase in "ABC"
        ]
        phases = [value for value in phases if value is not None]
        if not total and phases:
            return sum(phases)
        return total

    def get_household_active_power(self) -> tuple[float | None, bool]:
        """Puissance active du foyer et indicateur d'estimation.

        SiteConsumptionMeter donne S et Q par phase : P = sqrt(S² - Q²), exact.
        La TiC ne donne que S : on renvoie S comme approximation de P.
        """
        total = 0.0
        has_phase = False
        estimated = False
        for phase in "ABC":
            s_va = self.get_household_value(f"ApparentPower_Phase{phase}_VA")
            if s_va is None:
                continue
            has_phase = True
            q_var = self.get_household_value(f"ReactivePower_Phase{phase}_var")
            if q_var is None:
                estimated = True
                q_var = 0
            total += max(s_va * s_va - q_var * q_var, 0) ** 0.5
        if has_phase:
            return total, estimated

        apparent = self.get_household_apparent_power()
        return apparent, apparent is not None


class PowerBoxConfigCoordinator(DataUpdateCoordinator):
    """Coordinateur pour la configuration (5 minutes)."""

    data: PowerBoxData

    def __init__(
        self,
        hass: HomeAssistant,
        api_client: PowerBoxAPIClient,
        config_entry: ConfigEntry | None = None,
    ) -> None:
        """Initialisation du coordinateur de configuration."""
        self.api_client = api_client
        self._last_successful_data = None
        self._last_success: float | None = None
        
        # Initialiser DataUpdateCoordinator
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name="Mobilize PowerBox Config",
            update_method=self.async_update_data,
            update_interval=SCAN_INTERVAL_CONFIG,
        )

    async def async_update_data(self) -> PowerBoxData:
        """Récupère la configuration."""
        _LOGGER.debug("[Config] Starting configuration update")
        try:
            configs_list = await self.hass.async_add_executor_job(
                self.api_client.fetch_data, "configs"
            )
            
            # Transformer la liste en dictionnaire
            configs = {}
            for config in configs_list:
                module = config.get("module_name", "")
                name = config.get("config_name", "")
                key = f"{module}.{name}"
                configs[key] = config
            
            _LOGGER.debug("[Config] Successfully fetched %d configuration parameters", len(configs))
            
            # Sauvegarder les données réussies
            result = PowerBoxData(meters_parsed={}, configs=configs)
            self._last_successful_data = result
            self._last_success = time.monotonic()
            
            return result
            
        except UpdateFailed as err:
            # La configuration change rarement, on peut garder les anciennes valeurs
            if _is_fresh(self._last_success, STALE_CONFIG_MAX_AGE):
                _LOGGER.warning(
                    "[Config] Erreur de mise à jour, conservation de la dernière configuration: %s",
                    err
                )
                return self._last_successful_data
            else:
                _LOGGER.error("[Config] Failed to update configuration (no recent data): %s", err)
                raise
                
        except Exception as err:
            if _is_fresh(self._last_success, STALE_CONFIG_MAX_AGE):
                _LOGGER.warning("[Config] Unexpected error, keeping previous config: %s", err)
                return self._last_successful_data
            _LOGGER.error("[Config] Failed to update configuration: %s", err)
            raise UpdateFailed(f"Erreur lors de la mise à jour de la configuration: {err}") from err

    def get_config_value(self, config_key: str):
        """Récupère une valeur de configuration."""
        if not self.data or not self.data.configs:
            return None

        config = self.data.configs.get(config_key)
        if config:
            return config.get("config_value")
        return None


class PowerBoxStatusCoordinator(DataUpdateCoordinator):
    """Coordinateur pour l'état de la borne, du branchement et la santé système (60s)."""

    data: PowerBoxData

    def __init__(
        self,
        hass: HomeAssistant,
        api_client: PowerBoxAPIClient,
        config_entry: ConfigEntry | None = None,
    ) -> None:
        """Initialisation du coordinateur de statut."""
        self.api_client = api_client
        self._last_successful_data = None
        self._last_success: float | None = None

        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name="Mobilize PowerBox Status",
            update_method=self.async_update_data,
            update_interval=SCAN_INTERVAL_STATUS,
        )

    async def async_update_data(self) -> PowerBoxData:
        """Récupère l'état du module de charge et des prises."""
        _LOGGER.debug("[Status] Starting status update")
        try:
            charging_module = await self.hass.async_add_executor_job(
                self.api_client.fetch_data, "status/chargingmodule"
            )
            custom_info = await self.hass.async_add_executor_job(
                self.api_client.fetch_data, "status/custominfo"
            )
            # Santé système (mémoire, CPU) : facultative, un compte sans accès
            # ne doit pas rendre l'état de la borne indisponible
            try:
                sys_state = await self.hass.async_add_executor_job(
                    self.api_client.fetch_data, "status/sys_state"
                )
            except UpdateFailed as err:
                _LOGGER.debug("[Status] sys_state indisponible: %s", err)
                sys_state = None

            result = PowerBoxData(
                meters_parsed={},
                status={
                    "chargingmodule": charging_module or {},
                    "custominfo": custom_info or {},
                    "sys_state": sys_state or {},
                },
            )
            self._last_successful_data = result
            self._last_success = time.monotonic()
            return result

        except UpdateFailed as err:
            if _is_fresh(self._last_success, STALE_DATA_MAX_AGE):
                _LOGGER.warning(
                    "[Status] Erreur de mise à jour, conservation du dernier état: %s", err
                )
                return self._last_successful_data
            _LOGGER.error("[Status] Failed to update status (no recent data): %s", err)
            raise

        except Exception as err:
            if _is_fresh(self._last_success, STALE_DATA_MAX_AGE):
                _LOGGER.warning("[Status] Unexpected error, keeping previous status: %s", err)
                return self._last_successful_data
            _LOGGER.error("[Status] Failed to update status: %s", err)
            raise UpdateFailed(f"Erreur lors de la mise à jour du statut: {err}") from err

    def _custominfo(self) -> dict:
        if not self.data or not self.data.status:
            return {}
        return self.data.status.get("custominfo") or {}

    def get_socket_value(self, key: str):
        """Récupère une valeur de la prise active (M3 = Type 2 par défaut)."""
        custom_info = self._custominfo()
        socket = custom_info.get(custom_info.get("ActiveSocket") or "M3") or {}
        return socket.get(key)

    def get_custominfo_value(self, key: str):
        """Récupère une valeur racine de /status/custominfo."""
        return self._custominfo().get(key)

    def get_charging_module_value(self, section: str, key: str):
        """Récupère une valeur de /status/chargingmodule (section 'states' ou 'basic')."""
        if not self.data or not self.data.status:
            return None
        module = self.data.status.get("chargingmodule") or {}
        return (module.get(section) or {}).get(key)

    def _sys_state(self) -> dict:
        if not self.data or not self.data.status:
            return {}
        return self.data.status.get("sys_state") or {}

    def _memory_kib(self, key: str) -> int | None:
        """Valeur mémoire de /status/sys_state ("330616K") en Kio."""
        value = (self._sys_state().get("memory") or {}).get(key)
        try:
            return int(str(value).rstrip("Kk"))
        except (TypeError, ValueError):
            return None

    def get_memory_available_mib(self) -> float | None:
        """Mémoire disponible (libre + cache) en Mio."""
        free, cached = self._memory_kib("free"), self._memory_kib("cached")
        if free is None:
            return None
        return round((free + (cached or 0)) / 1024, 1)

    def get_cpu_percent(self) -> float | None:
        """Charge CPU (100 - idle), en %."""
        try:
            return 100 - float((self._sys_state().get("cpu") or {})["idle"])
        except (KeyError, TypeError, ValueError):
            return None
