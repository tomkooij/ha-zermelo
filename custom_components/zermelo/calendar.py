"""Het rooster als agenda."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import Appointment, ZermeloError
from .coordinator import ZermeloConfigEntry, ZermeloCoordinator
from .entity import ZermeloEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZermeloConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Voeg de agenda toe."""
    async_add_entities([ZermeloCalendar(entry.runtime_data)])


class ZermeloCalendar(ZermeloEntity, CalendarEntity):
    """Agenda met alle afspraken."""

    def __init__(self, coordinator: ZermeloCoordinator) -> None:
        super().__init__(coordinator, "schedule")

    @property
    def event(self) -> CalendarEvent | None:
        """De huidige of eerstvolgende afspraak die doorgaat."""
        now = dt_util.utcnow()
        return next(
            (self._event(i) for i in self.coordinator.active() if i.end > now), None
        )

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Afspraken in een periode; buiten het bewaarde venster apart opgehaald."""
        data = self.coordinator.data
        if data and data.start <= start_date and end_date <= data.end:
            items = data.appointments
        else:
            try:
                items = await self.coordinator.async_fetch(start_date, end_date)
            except ZermeloError as err:
                raise HomeAssistantError(f"Zermelo: {err}") from err
        return [
            self._event(item)
            for item in items
            if item.start < end_date
            and item.end > start_date
            and (self.coordinator.show_cancelled or not item.cancelled)
        ]

    def _event(self, item: Appointment) -> CalendarEvent:
        summary = item.summary(self.coordinator.own_code)
        lines = [
            f"Lesuur: {item.time_slot}" if item.time_slot else "",
            f"Groep: {', '.join(item.groups)}" if item.groups else "",
            f"Docent: {', '.join(item.teachers)}" if item.teachers else "",
            item.change_description,
            item.remark,
        ]
        return CalendarEvent(
            start=dt_util.as_local(item.start),
            end=dt_util.as_local(item.end),
            summary=f"Vervalt: {summary}" if item.cancelled else summary,
            location=", ".join(item.locations) or None,
            description="\n".join(line for line in lines if line) or None,
            uid=str(item.id),
        )
