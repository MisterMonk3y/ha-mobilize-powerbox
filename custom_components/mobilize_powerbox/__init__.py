"""Intégration Mobilize PowerBox pour Home Assistant."""
from __future__ import annotations

import json
import logging
from typing import Any

import requests
import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_USERNAME, CONF_PASSWORD, CONF_NAME, Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.typing import ConfigType

from .const import (
    DOMAIN,
    DATA_COORDINATOR,
    DATA_DEVICE_INFO,
    DATA_UNDO_UPDATE_LISTENER,
    CONF_VERIFY_SSL,
    INTEGRATION_MANUFACTURER,
    INTEGRATION_MODEL,
    ATTR_DEVICE_ID,
    ATTR_SLOTS,
    CONF_CLOUD_CHARGE_POINT_ID,
    CONF_CLOUD_FIREBASE_REFRESH_TOKEN,
    CONF_CLOUD_REFRESH_TOKEN,
    DATA_CLOUD_COORDINATOR,
    DATA_CONFIG_SNAPSHOT,
    SERVICE_SET_CHARGE_SCHEDULE,
)
from .cloud import PowerBoxCloudCoordinator, create_cloud_client, has_cloud
from .schedule import ScheduleError, validate_slots
from .coordinator import (
    PowerBoxAPIClient,
    PowerBoxRealtimeCoordinator,
    PowerBoxConfigCoordinator,
    PowerBoxStatusCoordinator,
)

# Désactiver les avertissements SSL
requests.packages.urllib3.disable_warnings(
    requests.packages.urllib3.exceptions.InsecureRequestWarning
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SET_CHARGE_SCHEDULE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        vol.Required(ATTR_SLOTS): vol.Any(list, str),
    }
)


def _config_snapshot(entry: ConfigEntry) -> tuple[dict, dict]:
    """Configuration qui impose un rechargement (les jetons cloud tournent seuls)."""
    rotating = (CONF_CLOUD_REFRESH_TOKEN, CONF_CLOUD_FIREBASE_REFRESH_TOKEN)
    data = {k: v for k, v in entry.data.items() if k not in rotating}
    return data, dict(entry.options)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Enregistre le service de planning de charge (compte Mobilize requis)."""

    async def _set_charge_schedule(call: ServiceCall) -> ServiceResponse:
        raw_slots: Any = call.data[ATTR_SLOTS]
        if isinstance(raw_slots, str):
            try:
                raw_slots = json.loads(raw_slots)
            except ValueError as err:
                raise ServiceValidationError(
                    f"slots n'est pas une liste JSON valide : {err}"
                ) from err
        try:
            slots = validate_slots(raw_slots)
        except ScheduleError as err:
            raise ServiceValidationError(str(err)) from err

        coordinator = _cloud_coordinator_for_device(hass, call.data[ATTR_DEVICE_ID])
        result = await coordinator.async_set_schedule(slots)
        result["slots"] = [slot.as_dict() for slot in slots]
        return result

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_CHARGE_SCHEDULE,
        _set_charge_schedule,
        schema=SET_CHARGE_SCHEDULE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    return True


def _cloud_coordinator_for_device(
    hass: HomeAssistant, device_id: str
) -> PowerBoxCloudCoordinator:
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        raise ServiceValidationError(f"Appareil inconnu : {device_id}")
    for entry_id in device.config_entries:
        entry_data = hass.data.get(DOMAIN, {}).get(entry_id)
        if entry_data is None:
            continue
        coordinator = entry_data.get(DATA_CLOUD_COORDINATOR)
        if coordinator is None:
            raise ServiceValidationError(
                "Aucun compte Mobilize configuré pour cette borne : ajoute-le dans "
                "les options de l'intégration"
            )
        return coordinator
    raise ServiceValidationError("Cet appareil n'est pas une PowerBox chargée")


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Mobilize PowerBox from a config entry."""
    
    # Récupérer la configuration
    host = entry.data[CONF_HOST]
    username = entry.data[CONF_USERNAME]
    password = entry.data[CONF_PASSWORD]
    verify_ssl = entry.data.get(CONF_VERIFY_SSL, False)
    name = entry.data.get(CONF_NAME, "PowerBox Verso")
    
    base_url = f"https://{host}/v1.0"
    
    _LOGGER.info("Configuration de Mobilize PowerBox: %s", host)
    
    # Créer le client API partagé
    api_client = PowerBoxAPIClient(base_url, username, password, verify_ssl)
    
    # Créer les coordinateurs (temps réel + configuration + statut)
    coordinator_realtime = PowerBoxRealtimeCoordinator(hass, api_client, entry)
    coordinator_config = PowerBoxConfigCoordinator(hass, api_client, entry)
    coordinator_status = PowerBoxStatusCoordinator(hass, api_client, entry)
    
    # Faire les premières mises à jour
    await coordinator_realtime.async_config_entry_first_refresh()
    await coordinator_config.async_config_entry_first_refresh()
    await coordinator_status.async_config_entry_first_refresh()
    
    # Informations sur l'appareil
    device_info = DeviceInfo(
        identifiers={(DOMAIN, host)},
        name=name,
        manufacturer=INTEGRATION_MANUFACTURER,
        model=INTEGRATION_MODEL,
        sw_version="1.0.0",
        configuration_url=f"https://{host}",
    )
    
    # Stocker les données
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = {
        DATA_COORDINATOR: coordinator_realtime,  # Pour compatibilité
        "coordinator_realtime": coordinator_realtime,
        "coordinator_config": coordinator_config,
        "coordinator_status": coordinator_status,
        "api_client": api_client,
        DATA_DEVICE_INFO: device_info,
        DATA_CONFIG_SNAPSHOT: _config_snapshot(entry),
    }

    # Compte Mobilize (optionnel) : planning de charge via le cloud. Une panne du
    # cloud ne bloque pas les entités locales ; une session expirée lance la
    # réauthentification
    if has_cloud(entry):
        cloud_client = create_cloud_client(hass, entry)
        coordinator_cloud = PowerBoxCloudCoordinator(
            hass, cloud_client, entry.data[CONF_CLOUD_CHARGE_POINT_ID], entry
        )
        await coordinator_cloud.async_refresh()
        hass.data[DOMAIN][entry.entry_id][DATA_CLOUD_COORDINATOR] = coordinator_cloud
    
    # Charger les plateformes
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    
    # Écouter les mises à jour d'options
    undo_listener = entry.add_update_listener(async_reload_entry)
    hass.data[DOMAIN][entry.entry_id][DATA_UNDO_UPDATE_LISTENER] = undo_listener
    
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    # Supprimer le listener
    undo_listener = hass.data[DOMAIN][entry.entry_id].get(DATA_UNDO_UPDATE_LISTENER)
    if undo_listener:
        undo_listener()
    
    # Décharger les plateformes
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    
    if unload_ok:
        # Fermer proprement la session HTTP
        api_client = hass.data[DOMAIN][entry.entry_id].get("api_client")
        if api_client:
            await hass.async_add_executor_job(api_client.close)
        coordinator_cloud = hass.data[DOMAIN][entry.entry_id].get(DATA_CLOUD_COORDINATOR)
        if coordinator_cloud:
            await hass.async_add_executor_job(coordinator_cloud.client.close)
        
        hass.data[DOMAIN].pop(entry.entry_id)
    
    return unload_ok


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry."""
    # Le renouvellement du refresh_token cloud met à jour l'entrée : pas de rechargement
    entry_data = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if entry_data and entry_data.get(DATA_CONFIG_SNAPSHOT) == _config_snapshot(entry):
        return
    # Rechargement par Home Assistant (contexte de l'entrée, états cohérents)
    await hass.config_entries.async_reload(entry.entry_id)
