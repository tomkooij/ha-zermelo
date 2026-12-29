"""Sensoren om automatiseringen op te bouwen."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import Appointment
from .coordinator import ZermeloConfigEntry, ZermeloCoordinator
from .entity import ZermeloEntity

PARALLEL_UPDATES = 0


def _details(item: Appointment, own_code: str) -> dict[str, Any]:
    return {
        "summary": item.summary(own_code),
        "start": dt_util.as_local(item.start).isoformat(),
        "end": dt_util.as_local(item.end).isoformat(),
        "time_slot": item.time_slot,
        "locations": list(item.locations),
        "groups": list(item.groups),
        "teachers": list(item.teachers),
        "cancelled": item.cancelled,
        "change": item.change_description,
    }


def _next_summary(coordinator: ZermeloCoordinator) -> str | None:
    item = coordinator.next_appointment()
    return item.summary(coordinator.own_code)[:255] if item else None


def _next_details(coordinator: ZermeloCoordinator) -> dict[str, Any] | None:
    item = coordinator.next_appointment()
    return _details(item, coordinator.own_code) if item else None


@dataclass(frozen=True, kw_only=True)
class ZermeloSensorDescription(SensorEntityDescription):
    """Sensor met zijn berekening."""

    value: Callable[[ZermeloCoordinator], str | int | datetime | None]
    attributes: Callable[[ZermeloCoordinator], dict[str, Any] | None] = lambda _: None


SENSORS = (
    ZermeloSensorDescription(
        key="next_appointment", value=_next_summary, attributes=_next_details
    ),
    ZermeloSensorDescription(
        key="day_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda c: min((i.start for i in c.school_day()), default=None),
        attributes=lambda c: {
            "lessons": [_details(i, c.own_code) for i in c.school_day()]
        },
    ),
    ZermeloSensorDescription(
        key="day_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda c: max((i.end for i in c.school_day()), default=None),
    ),
    ZermeloSensorDescription(
        key="changes",
        # Vertaalde eenheden toont HA altijd in het Engels; Zermelo is Nederlands.
        native_unit_of_measurement="wijzigingen",
        value=lambda c: len(c.changes()),
        attributes=lambda c: {
            "changes": [_details(i, c.own_code) for i in c.changes()]
        },
    ),
    ZermeloSensorDescription(
        key="token_expires",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda c: c.token_expires,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZermeloConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Voeg de sensoren toe."""
    async_add_entities(ZermeloSensor(entry.runtime_data, desc) for desc in SENSORS)


class ZermeloSensor(ZermeloEntity, SensorEntity):
    """Eén waarde uit het rooster."""

    entity_description: ZermeloSensorDescription
    _unrecorded_attributes = frozenset({"changes", "lessons"})

    def __init__(
        self, coordinator: ZermeloCoordinator, description: ZermeloSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> str | int | datetime | None:
        """De waarde."""
        return self.entity_description.value(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Details."""
        return self.entity_description.attributes(self.coordinator)
