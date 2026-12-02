"""Planning de charge via le compte Mobilize (cloud) : coordinateur et écriture."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .cloud_api import CloudAuthError, CloudError, MobilizeCloudClient, effective_keys
from .const import (
    CLOUD_TIMEZONE,
    CONF_CLOUD_CHARGE_POINT_ID,
    CONF_CLOUD_CLIENT_ID,
    CONF_CLOUD_FIREBASE_API_KEY,
    CONF_CLOUD_GIGYA_API_KEY,
    CONF_CLOUD_FIREBASE_REFRESH_TOKEN,
    CONF_CLOUD_REFRESH_TOKEN,
)
from .schedule import (
    Slot,
    cloud_dates_key,
    cloud_dates_to_local,
    slots_to_cloud_dates,
)

_LOGGER = logging.getLogger(__name__)

# Une lecture par heure au maximum (ne pas ressembler à un client abusif)
SCAN_INTERVAL_CLOUD = timedelta(hours=1)
# Firestore peut refléter l'écriture avec un léger délai
VERIFY_ATTEMPTS = 3
VERIFY_DELAY = 2  # secondes


def has_cloud(entry: ConfigEntry) -> bool:
    """L'entrée a-t-elle un compte Mobilize configuré ?"""
    return bool(entry.data.get(CONF_CLOUD_REFRESH_TOKEN))


def create_cloud_client(hass: HomeAssistant, entry: ConfigEntry) -> MobilizeCloudClient:
    """Client cloud qui enregistre dans l'entrée le refresh_token renouvelé."""

    def _store(key: str):
        def _store_token(token: str) -> None:
            # Appelé depuis l'executor : on repasse dans la boucle d'événements
            def _update() -> None:
                hass.config_entries.async_update_entry(
                    entry, data={**entry.data, key: token}
                )

            hass.loop.call_soon_threadsafe(_update)

        return _store_token

    return MobilizeCloudClient(
        *effective_keys(
            entry.data.get(CONF_CLOUD_GIGYA_API_KEY),
            entry.data.get(CONF_CLOUD_CLIENT_ID),
            entry.data.get(CONF_CLOUD_FIREBASE_API_KEY),
        ),
        entry.data[CONF_CLOUD_REFRESH_TOKEN],
        on_refresh_token=_store(CONF_CLOUD_REFRESH_TOKEN),
        firebase_refresh_token=entry.data.get(CONF_CLOUD_FIREBASE_REFRESH_TOKEN),
        on_firebase_refresh_token=_store(CONF_CLOUD_FIREBASE_REFRESH_TOKEN),
    )


class PowerBoxCloudCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Lit le planning de charge dans le cloud Mobilize (1 h)."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: MobilizeCloudClient,
        charge_point_id: str,
        config_entry: ConfigEntry | None = None,
    ) -> None:
        self.client = client
        self.charge_point_id = charge_point_id
        self.tz = ZoneInfo(CLOUD_TIMEZONE)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name="Mobilize PowerBox Cloud",
            update_interval=SCAN_INTERVAL_CLOUD,
        )

    async def _async_fetch(self) -> dict[str, Any]:
        return await self.hass.async_add_executor_job(
            self.client.get_charge_point_config, self.charge_point_id
        )

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self._async_fetch()
        except CloudAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except CloudError as err:
            raise UpdateFailed(str(err)) from err

    def local_slots(self, config: dict[str, Any] | None = None) -> list[dict[str, str]]:
        """Plages en heure locale, avec le décalage du jour."""
        config = self.data if config is None else config
        if not config:
            return []
        today = dt_util.now(self.tz).date()
        return cloud_dates_to_local(config.get("EcoModeDates"), today, self.tz)

    async def async_set_schedule(self, slots: list[Slot]) -> dict[str, Any]:
        """Écrit le planning s'il diffère, puis relit pour vérifier."""
        today = dt_util.now(self.tz).date()
        dates = slots_to_cloud_dates(slots, today, self.tz)
        wanted = cloud_dates_key(dates)

        try:
            current = await self._async_fetch()
            if (
                cloud_dates_key(current.get("EcoModeDates")) == wanted
                and _is_true(current.get("SmartCharge"))
            ):
                _LOGGER.debug("Planning cloud déjà à jour, aucune écriture")
                self.async_set_updated_data(current)
                return _result(False, dates, current)

            soc_min_level = _to_float(current.get("SocMinLevel"))
            _LOGGER.info(
                "Écriture du planning de charge cloud : %s",
                [slot.as_dict() for slot in slots],
            )
            accepted = await self.hass.async_add_executor_job(
                self.client.set_smart_charge,
                self.charge_point_id,
                True,
                dates,
                soc_min_level,
            )
            if not accepted:
                raise HomeAssistantError("Le cloud Mobilize a refusé le planning")

            after: dict[str, Any] = {}
            for attempt in range(VERIFY_ATTEMPTS):
                if attempt:
                    await asyncio.sleep(VERIFY_DELAY)
                after = await self._async_fetch()
                if cloud_dates_key(after.get("EcoModeDates")) == wanted:
                    break
            else:
                self.async_set_updated_data(after)
                raise HomeAssistantError(
                    "Planning relu différent du planning écrit : "
                    f"{after.get('EcoModeDates')!r} au lieu de {dates!r}"
                )
        except CloudAuthError as err:
            if self.config_entry:
                self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                f"Session Mobilize expirée, reconnexion nécessaire : {err}"
            ) from err
        except CloudError as err:
            raise HomeAssistantError(f"Erreur du cloud Mobilize : {err}") from err

        self.async_set_updated_data(after)
        return _result(True, dates, after)


def _is_true(value: Any) -> bool:
    return str(value).strip().lower() == "true"


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _result(written: bool, dates: str, config: dict[str, Any]) -> dict[str, Any]:
    return {
        "written": written,
        "dates": dates,
        "cloud_dates": config.get("EcoModeDates"),
    }
