# custom_components/HA_MEO_router_traffic_monitor/sensor.py

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfDataRate, UnitOfInformation
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN

if TYPE_CHECKING:
    from . import RouterTrafficSensorCoordinator

_LOGGER = logging.getLogger(__name__)

SPEED_UNIT = UnitOfDataRate.MEGABYTES_PER_SECOND
SIZE_UNIT = UnitOfInformation.BYTES

DIRECTIONS = (("download", "Download"), ("upload", "Upload"))
CATEGORIES = (("ethernet", "Ethernet"), ("wifi", "Wi-Fi"), ("global", "Global"))


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Router Traffic Sensor platform."""
    coordinator: RouterTrafficSensorCoordinator = hass.data[DOMAIN][config_entry.entry_id]

    entities: list[SensorEntity] = []

    # --- Sensores por interface ---
    for interface in coordinator.data["interfaces"]:
        for field, label in DIRECTIONS:
            entities.append(
                RouterTrafficSpeedSensor(
                    coordinator,
                    scope="interfaces",
                    key=interface,
                    field=field,
                    unique_suffix=f"{interface}_{field}_speed",
                    name=f"Router {interface} {label} Speed",
                )
            )
            entities.append(
                RouterTrafficTotalSensor(
                    coordinator,
                    scope="interfaces",
                    key=interface,
                    field=f"total_{field}",
                    unique_suffix=f"{interface}_acc_{field}",
                    name=f"Router {interface} {label} Total",
                )
            )

    # --- Sensores por categoria (Ethernet, Wi-Fi, Global) ---
    for category, cat_label in CATEGORIES:
        for field, label in DIRECTIONS:
            entities.append(
                RouterTrafficSpeedSensor(
                    coordinator,
                    scope="totals",
                    key=category,
                    field=field,
                    unique_suffix=f"total_{category}_{field}_speed",
                    name=f"Router {cat_label} {label} Speed",
                )
            )
            entities.append(
                RouterTrafficTotalSensor(
                    coordinator,
                    scope="totals",
                    key=category,
                    field=f"total_{field}",
                    unique_suffix=f"total_{category}_acc_{field}",
                    name=f"Router {cat_label} {label} Total",
                )
            )

    async_add_entities(entities)


class RouterTrafficSensorBase(CoordinatorEntity, SensorEntity):
    """Base class for router traffic sensors."""

    def __init__(
        self,
        coordinator: RouterTrafficSensorCoordinator,
        scope: str,
        key: str,
        field: str,
        unique_suffix: str,
        name: str,
        unit: str,
        device_class: SensorDeviceClass,
        state_class: SensorStateClass,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._scope = scope  # "interfaces" ou "totals"
        self._key = key      # nome da interface ou categoria
        self._field = field  # "download", "upload", "total_download", "total_upload"

        self._attr_name = name
        self._attr_unique_id = f"{DOMAIN}_{coordinator.config_entry.entry_id}_{unique_suffix}"
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_state_class = state_class

        self._attr_device_info = {
            "identifiers": {(DOMAIN, coordinator.config_entry.entry_id)},
            "name": coordinator.config_entry.title,
            "model": "Router",
            "manufacturer": "MEO",
        }

    def _node(self) -> dict | None:
        """Return this sensor's node from the coordinator data."""
        data = self.coordinator.data or {}
        return data.get(self._scope, {}).get(self._key)

    def _value(self):
        """Return this sensor's field from its node."""
        node = self._node()
        return node.get(self._field) if node else None

    @property
    def icon(self) -> str | None:
        """Return the icon to use in the frontend."""
        is_total = self._field.startswith("total_")
        if self._field.endswith("download"):
            return "mdi:download-box" if is_total else "mdi:arrow-down-bold"
        return "mdi:upload-box" if is_total else "mdi:arrow-up-bold"


class RouterTrafficSpeedSensor(RouterTrafficSensorBase):
    """Real-time speed (MB/s) of an interface or category."""

    _attr_suggested_display_precision = 3

    def __init__(self, coordinator, scope, key, field, unique_suffix, name) -> None:
        """Initialize the speed sensor."""
        super().__init__(
            coordinator,
            scope,
            key,
            field,
            unique_suffix,
            name,
            SPEED_UNIT,
            SensorDeviceClass.DATA_RATE,
            SensorStateClass.MEASUREMENT,
        )

    @property
    def native_value(self):
        """Return the speed, or None while there is no previous reading."""
        value = self._value()
        if value is None:
            return None
        return round(value, 4)


class RouterTrafficTotalSensor(RouterTrafficSensorBase, RestoreSensor):
    """
    Accumulated traffic (bytes) that survives Home Assistant restarts.

    value = last stored value + traffic counted by the client since this entity was added.
    """

    _attr_suggested_unit_of_measurement = UnitOfInformation.GIGABYTES
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator, scope, key, field, unique_suffix, name) -> None:
        """Initialize the accumulated sensor."""
        super().__init__(
            coordinator,
            scope,
            key,
            field,
            unique_suffix,
            name,
            SIZE_UNIT,
            SensorDeviceClass.DATA_SIZE,
            SensorStateClass.TOTAL_INCREASING,
        )
        self._base = 0           # valor restaurado da última execução
        self._acc_at_start = 0   # acumulado do cliente no momento em que a entidade foi adicionada

    async def async_added_to_hass(self) -> None:
        """Restore the previous total when the entity is added."""
        await super().async_added_to_hass()

        last = await self.async_get_last_sensor_data()
        if last is not None and last.native_value is not None:
            try:
                self._base = int(float(last.native_value))
            except (TypeError, ValueError):
                _LOGGER.debug("Could not restore previous value for %s", self.entity_id)

        self._acc_at_start = self._value() or 0

    @property
    def native_value(self):
        """Return restored total plus what has been counted since."""
        acc = self._value()
        if acc is None:
            return None
        return self._base + max(acc - self._acc_at_start, 0)