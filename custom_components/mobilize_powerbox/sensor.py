"""Capteurs pour Mobilize PowerBox."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.const import (
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfPower,
    UnitOfEnergy,
    UnitOfReactivePower,
    UnitOfInformation,
    PERCENTAGE,
    EntityCategory,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.config_entries import ConfigEntry

from .const import DOMAIN, ATTR_SOURCE, ATTR_ESTIMATED, DATA_CLOUD_COORDINATOR
from .cloud import PowerBoxCloudCoordinator
from .schedule import ScheduleError, utc_slots
from .coordinator import (
    PowerBoxRealtimeCoordinator,
    PowerBoxConfigCoordinator,
    PowerBoxStatusCoordinator,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
):
    """Configuration des capteurs depuis une config entry."""
    
    # Récupérer les coordinateurs depuis hass.data
    domain_data = hass.data[DOMAIN][entry.entry_id]
    coordinator_realtime: PowerBoxRealtimeCoordinator = domain_data["coordinator_realtime"]
    coordinator_config: PowerBoxConfigCoordinator = domain_data["coordinator_config"]
    coordinator_status: PowerBoxStatusCoordinator = domain_data["coordinator_status"]
    device_info = domain_data["device_info"]
    
    # Créer les capteurs temps réel
    realtime_sensors = [
        PowerBoxCurrentSensor(coordinator_realtime, device_info),
        PowerBoxVoltageSensor(coordinator_realtime, device_info),
        PowerBoxPowerSensor(coordinator_realtime, device_info),
        PowerBoxSessionEnergySensor(coordinator_realtime, device_info),
        PowerBoxTotalEnergySensor(coordinator_realtime, device_info),
        PowerBoxTicCurrentSensor(coordinator_realtime, device_info),
        PowerBoxTicPowerSensor(coordinator_realtime, device_info),
        PowerBoxHouseholdActivePowerSensor(coordinator_realtime, device_info),
        PowerBoxReactivePowerSensor(coordinator_realtime, device_info),
        PowerBoxApparentPowerSensor(coordinator_realtime, device_info),
        PowerBoxPowerFactorSensor(coordinator_realtime, device_info),
        PowerBoxInjectedEnergySensor(coordinator_realtime, device_info),
    ]
    
    # Créer les capteurs de configuration
    config_sensors = [
        PowerBoxMaxCurrentSensor(coordinator_config, device_info),
        PowerBoxHouseholdPowerLimitSensor(coordinator_config, device_info),
        PowerBoxDynamicLoadModeSensor(coordinator_config, device_info),
        PowerBoxChargerModeSensor(coordinator_config, device_info),
        PowerBoxCountrySensor(coordinator_config, device_info),
        PowerBoxInstallationTypeSensor(coordinator_config, device_info),
        PowerBoxV2GContractSensor(coordinator_config, device_info),
        PowerBoxGridProfileSensor(coordinator_config, device_info),
        PowerBoxEmergencyStopSensor(coordinator_config, device_info),
        PowerBoxGridTopologySensor(coordinator_config, device_info),
        PowerBoxDesignPowerSensor(coordinator_config, device_info),
        PowerBoxOfflineCurrentLimitSensor(coordinator_config, device_info),
        PowerBoxPhaseImbalanceSensor(coordinator_config, device_info),
    ]
    
    # Créer les capteurs d'état de la borne
    status_sensors = [
        PowerBoxStatusSensor(coordinator_status, device_info, description)
        for description in STATUS_SENSORS
    ]
    
    # Planning de charge : seulement si un compte Mobilize est configuré
    cloud_sensors = []
    coordinator_cloud = domain_data.get(DATA_CLOUD_COORDINATOR)
    if coordinator_cloud is not None:
        cloud_sensors.append(PowerBoxChargeScheduleSensor(coordinator_cloud, device_info))

    async_add_entities(realtime_sensors + config_sensors + status_sensors, True)
    # Déjà lu au démarrage : pas de relecture du cloud à l'ajout
    if cloud_sensors:
        async_add_entities(cloud_sensors)


# ============================================================================
# CAPTEURS TEMPS RÉEL (depuis /meters) - Coordinateur 10s
# ============================================================================

class PowerBoxCurrentSensor(CoordinatorEntity, SensorEntity):
    """Capteur de courant de charge actuel."""

    def __init__(self, coordinator: PowerBoxRealtimeCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Courant"
        self._attr_unique_id = f"powerbox_current"
        self._attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
        self._attr_device_class = SensorDeviceClass.CURRENT
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_live_charge_value("Current_mA")
        if value is not None:
            self._attr_native_value = round(value / 1000, 2)  # mA vers A
        else:
            self._attr_native_value = 0
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxVoltageSensor(CoordinatorEntity, SensorEntity):
    """Capteur de tension."""

    def __init__(self, coordinator: PowerBoxRealtimeCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Tension"
        self._attr_unique_id = f"powerbox_voltage"
        self._attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT
        self._attr_device_class = SensorDeviceClass.VOLTAGE
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_live_charge_value("Voltage_mV")
        if value is not None:
            self._attr_native_value = round(value / 1000, 1)  # mV vers V
        else:
            self._attr_native_value = None
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxPowerSensor(CoordinatorEntity, SensorEntity):
    """Capteur de puissance active."""

    def __init__(self, coordinator: PowerBoxRealtimeCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Puissance"
        self._attr_unique_id = f"powerbox_power"
        self._attr_native_unit_of_measurement = UnitOfPower.WATT
        self._attr_device_class = SensorDeviceClass.POWER
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_live_charge_value("ActivePower_W")
        if value is not None:
            self._attr_native_value = round(value, 0)
        else:
            self._attr_native_value = 0
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxSessionEnergySensor(CoordinatorEntity, SensorEntity):
    """Capteur d'énergie de la session de charge en cours."""

    def __init__(self, coordinator: PowerBoxRealtimeCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Énergie Session"
        self._attr_unique_id = f"powerbox_session_energy"
        self._attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
        self._attr_device_class = SensorDeviceClass.ENERGY
        self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_meter_value("EVPLCCom-Virtual-Meter", "SessionTotalEnergy_Ws")
        if value is not None:
            self._attr_native_value = round(value / 3600 / 1000, 2)  # Ws vers kWh
        else:
            self._attr_native_value = 0
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxTotalEnergySensor(CoordinatorEntity, SensorEntity):
    """Capteur d'énergie totale de la borne (depuis l'installation)."""

    def __init__(self, coordinator: PowerBoxRealtimeCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Énergie Totale"
        self._attr_unique_id = f"powerbox_total_energy"
        self._attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
        self._attr_device_class = SensorDeviceClass.ENERGY
        self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_meter_value("Power Board Meter", "ActiveEnergy_Ws")
        if value is not None:
            self._attr_native_value = round(value / 3600 / 1000, 1)  # Ws vers kWh
        else:
            self._attr_native_value = None
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxTicCurrentSensor(CoordinatorEntity, SensorEntity):
    """Capteur de courant TiC (téléinformation client)."""

    def __init__(self, coordinator: PowerBoxRealtimeCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Courant TiC"
        self._attr_unique_id = f"powerbox_tic_current"
        self._attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
        self._attr_device_class = SensorDeviceClass.CURRENT
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_household_value("Current_PhaseA_mA")
        if value is not None:
            self._attr_native_value = round(value / 1000, 2)  # mA vers A
        else:
            self._attr_native_value = None
        self._attr_extra_state_attributes = {
            ATTR_SOURCE: self.coordinator.get_household_meter_model()
        }
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxTicPowerSensor(CoordinatorEntity, SensorEntity):
    """Capteur de puissance apparente TiC."""

    def __init__(self, coordinator: PowerBoxRealtimeCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Puissance TiC"
        self._attr_unique_id = f"powerbox_tic_power"
        self._attr_native_unit_of_measurement = "VA"  # Volt-Ampère
        self._attr_device_class = SensorDeviceClass.APPARENT_POWER
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_household_apparent_power()
        if value is not None:
            self._attr_native_value = round(value, 0)
        else:
            self._attr_native_value = None
        self._attr_extra_state_attributes = {
            ATTR_SOURCE: self.coordinator.get_household_meter_model()
        }
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxHouseholdActivePowerSensor(CoordinatorEntity, SensorEntity):
    """Capteur de puissance active du foyer (W)."""

    def __init__(self, coordinator: PowerBoxRealtimeCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Puissance Active Foyer"
        self._attr_unique_id = f"powerbox_household_active_power"
        self._attr_native_unit_of_measurement = UnitOfPower.WATT
        self._attr_device_class = SensorDeviceClass.POWER
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_icon = "mdi:home-lightning-bolt"
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value, estimated = self.coordinator.get_household_active_power()
        if value is not None:
            self._attr_native_value = round(value, 0)
        else:
            self._attr_native_value = None
        self._attr_extra_state_attributes = {
            ATTR_SOURCE: self.coordinator.get_household_meter_model(),
            # Sans puissance réactive (TiC), la valeur est la puissance apparente
            ATTR_ESTIMATED: estimated,
        }
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


# ============================================================================
# CAPTEURS DE CONFIGURATION (depuis /configs) - Coordinateur 5min
# ============================================================================

class PowerBoxMaxCurrentSensor(CoordinatorEntity, SensorEntity):
    """Capteur de courant maximum configuré."""

    def __init__(self, coordinator: PowerBoxConfigCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Courant Maximum"
        self._attr_unique_id = f"powerbox_max_current"
        self._attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
        self._attr_device_class = SensorDeviceClass.CURRENT
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_config_value("ChargerApp.ACCharging.maxCurrent_mA")
        if value:
            try:
                self._attr_native_value = round(int(value) / 1000, 2)  # mA vers A
            except (ValueError, TypeError):
                self._attr_native_value = None
        else:
            self._attr_native_value = None
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxHouseholdPowerLimitSensor(CoordinatorEntity, SensorEntity):
    """Capteur de limite de puissance du foyer."""

    def __init__(self, coordinator: PowerBoxConfigCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Limite Puissance Foyer"
        self._attr_unique_id = f"powerbox_household_power_limit"
        self._attr_native_unit_of_measurement = UnitOfPower.WATT
        self._attr_device_class = SensorDeviceClass.POWER
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_config_value("ihal.household.PowerLimit_W")
        if value:
            try:
                self._attr_native_value = int(value)
            except (ValueError, TypeError):
                self._attr_native_value = None
        else:
            self._attr_native_value = None
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxDynamicLoadModeSensor(CoordinatorEntity, SensorEntity):
    """Capteur du mode de gestion dynamique de charge."""

    def __init__(self, coordinator: PowerBoxConfigCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Mode Gestion Dynamique"
        self._attr_unique_id = f"powerbox_dynamic_load_mode"
        self._attr_icon = "mdi:sync"
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_config_value("DynamicLoadManager.CurrentSet")
        self._attr_native_value = value if value else "unknown"
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxChargerModeSensor(CoordinatorEntity, SensorEntity):
    """Capteur du mode de charge."""

    def __init__(self, coordinator: PowerBoxConfigCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Mode de Charge"
        self._attr_unique_id = f"powerbox_charger_mode"
        self._attr_icon = "mdi:ev-station"
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_config_value("ChargerMode.CurrentSet")
        self._attr_native_value = value if value else "unknown"
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxCountrySensor(CoordinatorEntity, SensorEntity):
    """Capteur du pays configuré."""

    def __init__(self, coordinator: PowerBoxConfigCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Pays"
        self._attr_unique_id = f"powerbox_country"
        self._attr_icon = "mdi:flag"
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_config_value("product.countryName")
        self._attr_native_value = value if value else "unknown"
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxInstallationTypeSensor(CoordinatorEntity, SensorEntity):
    """Capteur du type d'installation."""

    def __init__(self, coordinator: PowerBoxConfigCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Type d'Installation"
        self._attr_unique_id = f"powerbox_installation_type"
        self._attr_icon = "mdi:home-lightning-bolt"
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_config_value("product.installationType")
        self._attr_native_value = value if value else "unknown"
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


# ============================================================================
# CAPTEURS TEMPS RÉEL ADDITIONNELS (Power Board Meter)
# ============================================================================

class PowerBoxReactivePowerSensor(CoordinatorEntity, SensorEntity):
    """Capteur de puissance réactive réseau."""

    def __init__(self, coordinator: PowerBoxRealtimeCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Puissance Réactive"
        self._attr_unique_id = "powerbox_reactive_power"
        self._attr_native_unit_of_measurement = UnitOfReactivePower.VOLT_AMPERE_REACTIVE
        self._attr_device_class = SensorDeviceClass.REACTIVE_POWER
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_meter_value("Power Board Meter", "ReactivePower_var")
        if value is not None:
            self._attr_native_value = round(value, 0)
        else:
            self._attr_native_value = None
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxApparentPowerSensor(CoordinatorEntity, SensorEntity):
    """Capteur de puissance apparente réseau (Power Board)."""

    def __init__(self, coordinator: PowerBoxRealtimeCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Puissance Apparente Réseau"
        self._attr_unique_id = "powerbox_apparent_power_grid"
        self._attr_native_unit_of_measurement = "VA"
        self._attr_device_class = SensorDeviceClass.APPARENT_POWER
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_meter_value("Power Board Meter", "ApparentPower_VA")
        if value is not None:
            self._attr_native_value = round(value, 0)
        else:
            self._attr_native_value = None
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxPowerFactorSensor(CoordinatorEntity, SensorEntity):
    """Capteur de facteur de puissance réseau (API en milli-unités)."""

    def __init__(self, coordinator: PowerBoxRealtimeCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Facteur de Puissance"
        self._attr_unique_id = "powerbox_power_factor"
        self._attr_native_unit_of_measurement = None
        self._attr_device_class = SensorDeviceClass.POWER_FACTOR
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_meter_value("Power Board Meter", "PowerFactor")
        if value is not None:
            self._attr_native_value = round(value / 1000, 3)
        else:
            self._attr_native_value = None
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxInjectedEnergySensor(CoordinatorEntity, SensorEntity):
    """Capteur d'énergie injectée au réseau (V2G / surplus)."""

    def __init__(self, coordinator: PowerBoxRealtimeCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Énergie Injectée Totale"
        self._attr_unique_id = "powerbox_injected_energy"
        self._attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
        self._attr_device_class = SensorDeviceClass.ENERGY
        self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_meter_value("Power Board Meter", "ActiveEnergyNegative_Ws")
        if value is not None:
            self._attr_native_value = round(value / 3600 / 1000, 1)
        else:
            self._attr_native_value = None
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


# ============================================================================
# CAPTEURS DE CONFIGURATION ADDITIONNELS
# ============================================================================

class PowerBoxV2GContractSensor(CoordinatorEntity, SensorEntity):
    """Capteur de l'état du contrat V2G."""

    def __init__(self, coordinator: PowerBoxConfigCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Contrat V2G"
        self._attr_unique_id = "powerbox_v2g_contract"
        self._attr_icon = "mdi:car-electric"
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_config_value("V2GContracts.CurrentSet")
        self._attr_native_value = value if value else "unknown"
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxGridProfileSensor(CoordinatorEntity, SensorEntity):
    """Capteur du profil réseau sélectionné."""

    def __init__(self, coordinator: PowerBoxConfigCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Profil Réseau"
        self._attr_unique_id = "powerbox_grid_profile"
        self._attr_icon = "mdi:transmission-tower"
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_config_value("GridCodesProfile.SelectedProfile")
        self._attr_native_value = value if value else "unknown"
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxEmergencyStopSensor(CoordinatorEntity, SensorEntity):
    """Capteur de l'état de l'arrêt d'urgence."""

    def __init__(self, coordinator: PowerBoxConfigCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Arrêt d'Urgence"
        self._attr_unique_id = "powerbox_emergency_stop"
        self._attr_icon = "mdi:alert-octagon"
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_config_value("ihal.EmergencyStop.reaction")
        self._attr_native_value = value if value else "unknown"
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxGridTopologySensor(CoordinatorEntity, SensorEntity):
    """Capteur de la topologie réseau (mono/tri)."""

    def __init__(self, coordinator: PowerBoxConfigCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Topologie Réseau"
        self._attr_unique_id = "powerbox_grid_topology"
        self._attr_icon = "mdi:sine-wave"
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_config_value("GridCodes.GridTopology")
        self._attr_native_value = value if value else "unknown"
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxDesignPowerSensor(CoordinatorEntity, SensorEntity):
    """Capteur de la puissance active de conception."""

    def __init__(self, coordinator: PowerBoxConfigCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Puissance de Conception"
        self._attr_unique_id = "powerbox_design_power"
        self._attr_native_unit_of_measurement = UnitOfPower.WATT
        self._attr_device_class = SensorDeviceClass.POWER
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_config_value("GridCodes.DesignActivePower_W")
        if value:
            try:
                self._attr_native_value = int(value)
            except (ValueError, TypeError):
                self._attr_native_value = None
        else:
            self._attr_native_value = None
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxOfflineCurrentLimitSensor(CoordinatorEntity, SensorEntity):
    """Capteur de la limite de courant hors ligne."""

    def __init__(self, coordinator: PowerBoxConfigCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Courant Max Hors Ligne"
        self._attr_unique_id = "powerbox_offline_current_limit"
        self._attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
        self._attr_device_class = SensorDeviceClass.CURRENT
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        value = self.coordinator.get_config_value(
            "EnergyManager.EnergyMgr.ocpp.offlineCurrentLimit_mA"
        )
        if value:
            try:
                self._attr_native_value = round(int(value) / 1000, 2)
            except (ValueError, TypeError):
                self._attr_native_value = None
        else:
            self._attr_native_value = None
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


class PowerBoxPhaseImbalanceSensor(CoordinatorEntity, SensorEntity):
    """Capteur de l'état de la limitation de déséquilibre de phases."""

    def __init__(self, coordinator: PowerBoxConfigCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self._attr_name = "PowerBox Déséquilibre de Phases"
        self._attr_unique_id = "powerbox_phase_imbalance"
        self._attr_icon = "mdi:scale-balance"
        self._attr_device_info = device_info

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        enabled = self.coordinator.get_config_value("EnergyManager.imbalance.enabled")
        value = self.coordinator.get_config_value("EnergyManager.imbalance.value")
        if enabled is None:
            self._attr_native_value = "unknown"
        elif str(enabled).lower() == "true":
            self._attr_native_value = value if value is not None else "enabled"
        else:
            self._attr_native_value = "Off"
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


# ============================================================================
# CAPTEURS D'ÉTAT (depuis /status/chargingmodule et /status/custominfo)
# ============================================================================

@dataclass(frozen=True, kw_only=True)
class PowerBoxStatusSensorDescription(SensorEntityDescription):
    """Description d'un capteur d'état PowerBox."""

    value_fn: Callable[[PowerBoxStatusCoordinator], str | int | None]


def _to_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


STATUS_SENSORS: tuple[PowerBoxStatusSensorDescription, ...] = (
    PowerBoxStatusSensorDescription(
        key="charging_state",
        name="PowerBox État de Charge",
        icon="mdi:ev-station",
        value_fn=lambda c: c.get_socket_value("ChargingState"),
    ),
    PowerBoxStatusSensorDescription(
        key="charging_process",
        name="PowerBox Processus de Charge",
        icon="mdi:progress-clock",
        value_fn=lambda c: c.get_charging_module_value("states", "ChargingProcess"),
    ),
    PowerBoxStatusSensorDescription(
        key="session_state",
        name="PowerBox Session",
        icon="mdi:timeline-clock",
        value_fn=lambda c: c.get_charging_module_value("states", "Session"),
    ),
    PowerBoxStatusSensorDescription(
        key="availability",
        name="PowerBox Disponibilité",
        icon="mdi:check-network",
        value_fn=lambda c: c.get_charging_module_value("states", "Availability"),
    ),
    PowerBoxStatusSensorDescription(
        key="operation_state",
        name="PowerBox Fonctionnement",
        icon="mdi:cog-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.get_charging_module_value("states", "Operation"),
    ),
    PowerBoxStatusSensorDescription(
        key="pilot_state",
        name="PowerBox État Pilote",
        icon="mdi:sine-wave",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.get_charging_module_value("basic", "CP")
        or c.get_socket_value("state"),
    ),
    PowerBoxStatusSensorDescription(
        key="cable_type",
        name="PowerBox Type de Câble",
        icon="mdi:power-plug",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.get_charging_module_value("basic", "PP"),
    ),
    PowerBoxStatusSensorDescription(
        key="pwm",
        name="PowerBox PWM Pilote",
        icon="mdi:square-wave",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: _to_int(c.get_socket_value("PWM")),
    ),
    PowerBoxStatusSensorDescription(
        key="memory_available",
        name="PowerBox Mémoire Disponible",
        icon="mdi:memory",
        native_unit_of_measurement=UnitOfInformation.MEBIBYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.get_memory_available_mib(),
    ),
    PowerBoxStatusSensorDescription(
        key="cpu_usage",
        name="PowerBox Charge CPU",
        icon="mdi:cpu-32-bit",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.get_cpu_percent(),
    ),
)


class PowerBoxStatusSensor(CoordinatorEntity, SensorEntity):
    """Capteur d'état de la borne et du branchement."""

    entity_description: PowerBoxStatusSensorDescription

    def __init__(
        self,
        coordinator: PowerBoxStatusCoordinator,
        device_info,
        description: PowerBoxStatusSensorDescription,
    ):
        """Initialisation."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_name = description.name
        self._attr_unique_id = f"powerbox_{description.key}"
        self._attr_device_info = device_info
        self._attr_native_value = description.value_fn(coordinator)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Mise à jour du capteur avec les données du coordinateur."""
        self._attr_native_value = self.entity_description.value_fn(self.coordinator)
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Retourne si l'entité est disponible."""
        return self.coordinator.last_update_success


# ============================================================================
# PLANNING DE CHARGE (compte Mobilize, cloud) - Coordinateur 1 h
# ============================================================================


class PowerBoxChargeScheduleSensor(CoordinatorEntity, SensorEntity):
    """Planning de charge enregistré dans le cloud Mobilize."""

    _attr_icon = "mdi:calendar-clock"

    def __init__(self, coordinator: PowerBoxCloudCoordinator, device_info):
        """Initialisation."""
        super().__init__(coordinator)
        self.entity_id = "sensor.powerbox_charge_schedule"
        self._attr_name = "PowerBox Planning de charge"
        self._attr_unique_id = "powerbox_charge_schedule"
        self._attr_device_info = device_info

    @property
    def available(self) -> bool:
        """Disponible si la dernière lecture du cloud a réussi."""
        return self.coordinator.last_update_success and bool(self.coordinator.data)

    @property
    def native_value(self) -> str | None:
        """Plages en heure locale, ex. « 01:04-07:04, 15:04-17:04 »."""
        data = self.coordinator.data
        if not data:
            return None
        if str(data.get("SmartCharge")).lower() != "true":
            return "Désactivé"
        slots = self.coordinator.local_slots()
        if not slots:
            return "Aucune plage"
        return ", ".join(f"{slot['start']}-{slot['end']}" for slot in slots)

    @property
    def extra_state_attributes(self) -> dict:
        """Plages locales et UTC, valeur brute du cloud."""
        data = self.coordinator.data or {}
        try:
            slots_utc = utc_slots(data.get("EcoModeDates"))
            slots = self.coordinator.local_slots()
        except ScheduleError:
            slots_utc, slots = [], []
        return {
            "slots": slots,
            "slots_utc": slots_utc,
            "smart_charge": str(data.get("SmartCharge")).lower() == "true",
            "soc_min_level": data.get("SocMinLevel"),
            "eco_mode_dates": data.get("EcoModeDates"),
            "charge_point_id": self.coordinator.charge_point_id,
        }
