from __future__ import annotations

import logging
import time
from typing import Optional

from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, UnitOfTime
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    DOMAIN,
    CONF_ADDRESS,
    CONF_NAME,
    DATA_COORDINATOR,
    SIGNAL_MINUTES_FMT,
    SIGNAL_REFRESH_FMT,
    SIGNAL_STATE_FMT,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    coord = data[DATA_COORDINATOR]
    name = entry.data.get(CONF_NAME) or "BWT Cosmy"
    address = (entry.unique_id or entry.data.get(CONF_ADDRESS) or "").strip().upper()

    async_add_entities(
        [
            CosmyMinutesSensor(coord, address, name),
            CosmyOperatingHoursSensor(coord, address, name),
        ]
    )


class CosmyMinutesSensor(SensorEntity):
    """Remaining cleaning minutes via the shared BLE coordinator.

    Availability mirrors the BLE connection:
    - unavailable if robot/proxy is disconnected,
    - when connected: 0 if idle, N>0 if cleaning.
    """

    _attr_icon = "mdi:clock-outline"
    _attr_native_unit_of_measurement = "min"
    _attr_should_poll = False

    def __init__(self, coord, address: str, name: str) -> None:
        self.coordinator = coord
        self.address = address

        # minutes value (None when unavailable)
        self._minutes: Optional[int] = (
            int(coord.minutes) if coord.available else None
        )

        # Unique ID to persist the entity
        base = address.replace(":", "").lower()
        self._attr_unique_id = f"{DOMAIN}_{base}_minutes"

        # Use translations: "<device name>: <translated entity name>"
        self._attr_has_entity_name = True
        self._attr_translation_key = "cleaning_minutes"

        # Attach to the same device as the switch
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{DOMAIN}_{base}")},
            connections={(dr.CONNECTION_BLUETOOTH, address)},
            name=name,
            manufacturer="BWT",
            model="Cosmy",
        )

        # availability follows coordinator
        self._attr_available = coord.available

        # Dispatcher plumbing
        self._signal_minutes = SIGNAL_MINUTES_FMT.format(addr=base)
        self._signal_refresh = SIGNAL_REFRESH_FMT.format(addr=base)
        self._unsub_minutes = None

    async def async_added_to_hass(self) -> None:
        # Subscribe to minutes pushed by the coordinator (already on HA loop)
        self._unsub_minutes = async_dispatcher_connect(
            self.hass, self._signal_minutes, self._on_minutes
        )
        # Publish initial state (may be unavailable)
        self.async_write_ha_state()
        # Ask an immediate refresh for a fresh reading
        async_dispatcher_send(self.hass, self._signal_refresh)

    async def async_will_remove_from_hass(self) -> None:
        if self._unsub_minutes:
            self._unsub_minutes()
            self._unsub_minutes = None

    def _on_minutes(self, minutes: Optional[int]) -> None:
        """Dispatcher callback — reflect coordinator availability and minutes."""
        # Availability mirrors the coordinator
        self._attr_available = self.coordinator.available

        if not self._attr_available:
            # When disconnected, show sensor as unavailable (value None)
            self._minutes = None
        else:
            # Connected: if None (shouldn't happen), default to 0
            self._minutes = int(minutes) if minutes is not None else 0

        # Ensure state write happens on HA loop
        try:
            self.hass.loop.call_soon_threadsafe(self.async_write_ha_state)
        except Exception:
            self.hass.async_create_task(self.async_update_ha_state())

    @property
    def native_value(self) -> Optional[int]:
        # None when unavailable; otherwise minutes (0 when idle)
        return self._minutes

    async def async_update(self) -> None:
        # Manual update → ask the coordinator to refresh BLE status
        async_dispatcher_send(self.hass, self._signal_refresh)


class CosmyOperatingHoursSensor(SensorEntity, RestoreEntity):
    """Accumulated cleaning time observed by this Home Assistant instance."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_icon = "mdi:counter"
    _attr_should_poll = False
    _attr_suggested_display_precision = 2

    def __init__(self, coord, address: str, name: str) -> None:
        self.coordinator = coord
        self.address = address
        base = address.replace(":", "").lower()

        self._seconds = 0.0
        self._last_observed_at: Optional[float] = (
            time.monotonic() if coord.available and coord.cleaning is not None else None
        )
        self._last_cleaning = coord.cleaning if coord.available else None

        self._attr_unique_id = f"{DOMAIN}_{base}_operating_hours"
        self._attr_has_entity_name = True
        self._attr_translation_key = "operating_hours"
        self._attr_available = True
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{DOMAIN}_{base}")},
            connections={(dr.CONNECTION_BLUETOOTH, address)},
            name=name,
            manufacturer="BWT",
            model="Cosmy",
        )

        self._signal_state = SIGNAL_STATE_FMT.format(addr=base)
        self._unsub_state = None

    async def async_added_to_hass(self) -> None:
        """Restore the accumulated value before accepting coordinator updates."""
        last_state = await self.async_get_last_state()
        if last_state is not None and last_state.state not in (
            STATE_UNAVAILABLE,
            STATE_UNKNOWN,
        ):
            try:
                self._seconds = float(last_state.state) * 3600
            except (TypeError, ValueError):
                _LOGGER.warning(
                    "Cannot restore operating hours for %s from state %r",
                    self.address,
                    last_state.state,
                )

        self._unsub_state = async_dispatcher_connect(
            self.hass, self._signal_state, self._on_state
        )
        self.async_write_ha_state()

    async def async_will_remove_from_hass(self) -> None:
        if self._unsub_state:
            self._unsub_state()
            self._unsub_state = None

    def _on_state(self, cleaning: Optional[bool], _minutes: int) -> None:
        """Schedule status handling on Home Assistant's event loop."""
        self.hass.loop.call_soon_threadsafe(
            self._handle_state, cleaning
        )

    def _handle_state(self, cleaning: Optional[bool]) -> None:
        """Accumulate only intervals whose cleaning state is known."""
        observed_at = time.monotonic()
        if (
            self._last_cleaning is True
            and self._last_observed_at is not None
        ):
            self._seconds += max(0.0, observed_at - self._last_observed_at)

        state_known = self.coordinator.available and cleaning is not None
        self._last_cleaning = cleaning if state_known else None
        self._last_observed_at = observed_at if state_known else None
        self.async_write_ha_state()

    @property
    def native_value(self) -> float:
        return self._seconds / 3600
