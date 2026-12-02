"""Tests Home Assistant (nécessitent pytest-homeassistant-custom-component, Python 3.13+).

Ils vérifient qu'une entrée sans compte Mobilize se comporte comme avant, et le
service set_charge_schedule avec un cloud simulé.
"""
from __future__ import annotations

from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant import config_entries  # noqa: E402
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PASSWORD, CONF_USERNAME  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.data_entry_flow import FlowResultType  # noqa: E402
from homeassistant.exceptions import ServiceValidationError  # noqa: E402
from homeassistant.helpers import device_registry as dr  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

from custom_components.mobilize_powerbox.const import (  # noqa: E402
    CONF_CLOUD_CHARGE_POINT_ID,
    CONF_CLOUD_CLIENT_ID,
    CONF_CLOUD_FIREBASE_API_KEY,
    CONF_CLOUD_FIREBASE_REFRESH_TOKEN,
    CONF_CLOUD_GIGYA_API_KEY,
    CONF_CLOUD_REFRESH_TOKEN,
    CONF_VERIFY_SSL,
    DOMAIN,
)

LOCAL_DATA = {
    CONF_HOST: "192.0.2.10",
    CONF_USERNAME: "installer",
    CONF_PASSWORD: "pw",
    CONF_NAME: "PowerBox",
    CONF_VERIFY_SSL: False,
}
CLOUD_DATA = {
    CONF_CLOUD_GIGYA_API_KEY: "g",
    CONF_CLOUD_CLIENT_ID: "c",
    CONF_CLOUD_FIREBASE_API_KEY: "f",
    CONF_CLOUD_REFRESH_TOKEN: "r",
    CONF_CLOUD_FIREBASE_REFRESH_TOKEN: "fr",
    CONF_CLOUD_CHARGE_POINT_ID: "PBX-1",
}
LOGIN_TOKENS = {
    CONF_CLOUD_REFRESH_TOKEN: "refresh",
    CONF_CLOUD_FIREBASE_REFRESH_TOKEN: "fb-refresh",
}
WINTER_CLOUD = (
    "2026-12-02T00:04:00.000Z,2026-12-02T06:04:00.000Z,"
    "2026-12-02T14:04:00.000Z,2026-12-02T16:04:00.000Z"
)
WINTER = [{"start": "01:04", "end": "07:04"}, {"start": "15:04", "end": "17:04"}]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


def _fake_local_fetch(endpoint):
    if endpoint == "meters":
        return []
    if endpoint == "configs":
        return []
    return {}


@pytest.fixture
def local_api():
    with patch(
        "custom_components.mobilize_powerbox.coordinator.PowerBoxAPIClient.fetch_data",
        side_effect=_fake_local_fetch,
    ):
        yield


class FakeCloud:
    """Client cloud simulé : stocke le planning comme le ferait Firestore."""

    def __init__(self, dates=WINTER_CLOUD):
        self.config = {"EcoModeDates": dates, "SmartCharge": "true", "SocMinLevel": "0"}
        self.writes = []

    def get_charge_point_config(self, charge_point_id):
        return dict(self.config)

    def set_smart_charge(self, charge_point_id, value, dates, soc_min_level):
        self.writes.append((value, dates, soc_min_level))
        self.config = {
            "EcoModeDates": dates,
            "SmartCharge": str(value).lower(),
            "SocMinLevel": str(int(soc_min_level)),
        }
        return True

    def close(self):
        pass


async def _setup(hass: HomeAssistant, data: dict, cloud: FakeCloud | None = None):
    entry = MockConfigEntry(domain=DOMAIN, data=data, unique_id=data[CONF_HOST])
    entry.add_to_hass(hass)
    with patch(
        "custom_components.mobilize_powerbox.create_cloud_client",
        return_value=cloud,
    ) as create:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry, create


async def test_entry_without_cloud_unchanged(hass: HomeAssistant, local_api):
    entry, create_cloud = await _setup(hass, LOCAL_DATA)
    assert entry.state is config_entries.ConfigEntryState.LOADED
    create_cloud.assert_not_called()
    assert hass.states.get("sensor.powerbox_charge_schedule") is None
    assert hass.states.get("sensor.powerbox_courant") is not None

    device = dr.async_get(hass).async_get_device({(DOMAIN, LOCAL_DATA[CONF_HOST])})
    with pytest.raises(ServiceValidationError, match="Aucun compte Mobilize"):
        await hass.services.async_call(
            DOMAIN,
            "set_charge_schedule",
            {"device_id": device.id, "slots": WINTER},
            blocking=True,
        )


async def test_schedule_sensor(hass: HomeAssistant, local_api):
    await _setup(hass, {**LOCAL_DATA, **CLOUD_DATA}, FakeCloud())
    state = hass.states.get("sensor.powerbox_charge_schedule")
    assert state is not None
    assert state.attributes["slots_utc"] == [
        {"start": "00:04", "end": "06:04"},
        {"start": "14:04", "end": "16:04"},
    ]
    assert state.attributes["smart_charge"] is True


async def _call(hass, slots, return_response=True):
    device = dr.async_get(hass).async_get_device({(DOMAIN, LOCAL_DATA[CONF_HOST])})
    return await hass.services.async_call(
        DOMAIN,
        "set_charge_schedule",
        {"device_id": device.id, "slots": slots},
        blocking=True,
        return_response=return_response,
    )


async def test_service_skips_identical_schedule(hass: HomeAssistant, local_api, freezer):
    freezer.move_to(datetime(2026, 12, 2, 0, 30, tzinfo=ZoneInfo("Europe/Paris")))
    cloud = FakeCloud()
    await _setup(hass, {**LOCAL_DATA, **CLOUD_DATA}, cloud)
    result = await _call(hass, WINTER)
    assert result["written"] is False
    assert cloud.writes == []


async def test_service_writes_summer_and_verifies(hass: HomeAssistant, local_api, freezer):
    freezer.move_to(datetime(2027, 4, 1, 0, 30, tzinfo=ZoneInfo("Europe/Paris")))
    cloud = FakeCloud()
    await _setup(hass, {**LOCAL_DATA, **CLOUD_DATA}, cloud)
    summer = [{"start": "01:34", "end": "07:04"}, {"start": "15:34", "end": "18:04"}]
    result = await _call(hass, summer)
    assert result["written"] is True
    assert cloud.writes == [
        (
            True,
            "2027-03-31T23:34:00.000Z,2027-04-01T05:04:00.000Z,"
            "2027-04-01T13:34:00.000Z,2027-04-01T16:04:00.000Z",
            0.0,
        )
    ]
    state = hass.states.get("sensor.powerbox_charge_schedule")
    assert state.state == "01:34-07:04, 15:34-18:04"


async def test_service_rewrites_after_dst_change(hass: HomeAssistant, local_api, freezer):
    """Même planning local, mais heures UTC figées en hiver : on réécrit."""
    freezer.move_to(datetime(2027, 4, 1, 0, 30, tzinfo=ZoneInfo("Europe/Paris")))
    cloud = FakeCloud()
    await _setup(hass, {**LOCAL_DATA, **CLOUD_DATA}, cloud)
    result = await _call(hass, WINTER)
    assert result["written"] is True
    assert len(cloud.writes) == 1


@pytest.mark.parametrize(
    "slots",
    [
        [{"start": "01:00", "end": "07:00"}, {"start": "06:00", "end": "08:00"}],
        [{"start": "25:00", "end": "07:00"}],
        "pas du json",
    ],
)
async def test_service_validation(hass: HomeAssistant, local_api, slots):
    cloud = FakeCloud()
    await _setup(hass, {**LOCAL_DATA, **CLOUD_DATA}, cloud)
    with pytest.raises(ServiceValidationError):
        await _call(hass, slots, return_response=False)
    assert cloud.writes == []


async def test_config_flow_without_cloud_creates_same_entry(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(
        "custom_components.mobilize_powerbox.config_flow.validate_connection",
        return_value=True,
    ), patch(
        "custom_components.mobilize_powerbox.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], LOCAL_DATA
        )
        assert result["type"] is FlowResultType.MENU
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "finish"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == LOCAL_DATA


CLOUD_API = "custom_components.mobilize_powerbox.cloud_api"
NO_DEFAULT_KEYS = dict(
    DEFAULT_GIGYA_API_KEY="", DEFAULT_OIDC_CLIENT_ID="", DEFAULT_FIREBASE_API_KEY=""
)
BUILTIN_KEYS = dict(
    DEFAULT_GIGYA_API_KEY="builtin-g",
    DEFAULT_OIDC_CLIENT_ID="builtin-c",
    DEFAULT_FIREBASE_API_KEY="builtin-f",
)


def _flow_patches(login_return=(LOGIN_TOKENS, ["PBX-1"])):
    return (
        patch(
            "custom_components.mobilize_powerbox.config_flow.validate_connection",
            return_value=True,
        ),
        patch("custom_components.mobilize_powerbox.async_setup_entry", return_value=True),
        patch(
            "custom_components.mobilize_powerbox.config_flow.MobilizeCloudSteps._cloud_login",
            return_value=login_return,
        ),
    )


async def test_config_flow_with_builtin_keys(hass: HomeAssistant):
    """Clés fournies par l'intégration : connexion directe, aucune clé stockée."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    p1, p2, p3 = _flow_patches()
    with p1, p2, p3, patch.multiple(CLOUD_API, **BUILTIN_KEYS):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], LOCAL_DATA)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "cloud"}
        )
        assert result["type"] is FlowResultType.MENU
        assert result["menu_options"] == ["cloud_login", "cloud_auth"]
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "cloud_login"}
        )
        assert result["step_id"] == "cloud_login"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"email": "me@example.com", "password": "renault-pw"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # Ni l'e-mail ni le mot de passe Renault ID ne sont enregistrés
    assert "email" not in result["data"]
    assert "renault-pw" not in str(result["data"])
    assert result["data"] == {
        **LOCAL_DATA,
        **LOGIN_TOKENS,
        CONF_CLOUD_CHARGE_POINT_ID: "PBX-1",
    }


async def test_config_flow_without_builtin_keys_asks_for_them(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    p1, p2, p3 = _flow_patches()
    with p1, p2, p3, patch.multiple(CLOUD_API, **NO_DEFAULT_KEYS):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], LOCAL_DATA)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "cloud"}
        )
        assert result["step_id"] == "cloud_keys"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CLOUD_GIGYA_API_KEY: "g",
                CONF_CLOUD_CLIENT_ID: "c",
                CONF_CLOUD_FIREBASE_API_KEY: "f",
            },
        )
        assert result["type"] is FlowResultType.MENU
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "cloud_auth"}
        )
        assert result["step_id"] == "cloud_auth"
        assert "powerbox%3A%2F" in result["description_placeholders"]["auth_url"]
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"redirect_url": "powerbox:/?code=abc"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {**LOCAL_DATA, **CLOUD_DATA, **LOGIN_TOKENS}


async def test_options_clearing_key_overrides(hass: HomeAssistant, local_api):
    """Vider les clés dans les options revient à celles de l'intégration."""
    entry, _ = await _setup(hass, {**LOCAL_DATA, **CLOUD_DATA}, FakeCloud())
    new_tokens = {
        CONF_CLOUD_REFRESH_TOKEN: "refresh-new",
        CONF_CLOUD_FIREBASE_REFRESH_TOKEN: "fb-new",
    }
    # Sans remplacer async_setup_entry : le rechargement réel doit fonctionner
    p1, _, p3 = _flow_patches((new_tokens, ["PBX-1"]))
    with p1, p3, patch.multiple(CLOUD_API, **BUILTIN_KEYS), patch(
        "custom_components.mobilize_powerbox.create_cloud_client",
        return_value=FakeCloud(),
    ):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["menu_options"] == [
            "credentials", "cloud", "cloud_keys", "cloud_remove"
        ]
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "cloud_keys"}
        )
        result = await hass.config_entries.options.async_configure(result["flow_id"], {})
        assert result["type"] is FlowResultType.MENU
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "cloud_auth"}
        )
        assert result["step_id"] == "cloud_auth"
        assert "builtin-g" in result["description_placeholders"]["auth_url"]
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"redirect_url": "powerbox:/?code=abc"}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert CONF_CLOUD_GIGYA_API_KEY not in entry.data
    assert entry.data[CONF_CLOUD_REFRESH_TOKEN] == "refresh-new"
    assert entry.data[CONF_CLOUD_FIREBASE_REFRESH_TOKEN] == "fb-new"
    assert entry.data[CONF_CLOUD_CHARGE_POINT_ID] == "PBX-1"
    # Le rechargement après l'ajout du compte laisse l'intégration fonctionnelle
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert hass.states.get("sensor.powerbox_courant").state != "unavailable"
    assert hass.states.get("sensor.powerbox_charge_schedule").state != "unavailable"


async def test_options_credentials_step_still_works(hass: HomeAssistant, local_api):
    entry, _ = await _setup(hass, LOCAL_DATA)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert "cloud_remove" not in result["menu_options"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "credentials"}
    )
    assert result["step_id"] == "credentials"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        ("CloudInvalidCredentials", "cloud_invalid_auth"),
        ("CloudLoginStepRequired", "cloud_step_required"),
        ("CloudError", "cloud_connect"),
    ],
)
async def test_config_flow_password_errors(hass: HomeAssistant, error, expected):
    from custom_components.mobilize_powerbox import cloud_api

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(
        "custom_components.mobilize_powerbox.config_flow.validate_connection",
        return_value=True,
    ), patch(
        "custom_components.mobilize_powerbox.config_flow.MobilizeCloudSteps._cloud_login",
        side_effect=getattr(cloud_api, error)("x"),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], LOCAL_DATA)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "cloud"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "cloud_login"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"email": "me@example.com", "password": "pw"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "cloud_login"
    assert result["errors"] == {"base": expected}


async def test_reauth_with_password(hass: HomeAssistant, local_api):
    entry, _ = await _setup(hass, {**LOCAL_DATA, **CLOUD_DATA}, FakeCloud())
    new_tokens = {
        CONF_CLOUD_REFRESH_TOKEN: "refresh-new",
        CONF_CLOUD_FIREBASE_REFRESH_TOKEN: "fb-new",
    }
    with patch(
        "custom_components.mobilize_powerbox.config_flow.MobilizeCloudSteps._cloud_login",
        return_value=(new_tokens, ["PBX-1"]),
    ), patch(
        "custom_components.mobilize_powerbox.create_cloud_client",
        return_value=FakeCloud(),
    ):
        result = await entry.start_reauth_flow(hass)
        assert result["type"] is FlowResultType.MENU
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "cloud_login"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"email": "me@example.com", "password": "pw"}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_CLOUD_REFRESH_TOKEN] == "refresh-new"
    assert entry.data[CONF_CLOUD_FIREBASE_REFRESH_TOKEN] == "fb-new"
