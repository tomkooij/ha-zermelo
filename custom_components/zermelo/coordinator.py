"""Haalt het rooster op en deelt het met de entiteiten."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import Appointment, ZermeloAuthError, ZermeloClient, ZermeloError
from .const import (
    APPOINTMENT_TYPES,
    CONF_OWN_CODE,
    CONF_SHOW_CANCELLED,
    CONF_TYPES,
    CONF_USER,
    DAYS_AHEAD,
    DOMAIN,
    SCAN_INTERVAL,
    TOKEN_CHECK_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

type ZermeloConfigEntry = ConfigEntry[ZermeloCoordinator]


@dataclass(slots=True)
class ZermeloData:
    """Het rooster van vandaag tot en met DAYS_AHEAD."""

    start: datetime
    end: datetime
    appointments: list[Appointment]


class ZermeloCoordinator(DataUpdateCoordinator[ZermeloData]):
    """Ververst het rooster van één gebruiker."""

    config_entry: ZermeloConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ZermeloConfigEntry, client: ZermeloClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self.client = client
        self.user: str = entry.data[CONF_USER]
        self.own_code: str = entry.data[CONF_OWN_CODE]
        self.show_cancelled: bool = entry.options.get(CONF_SHOW_CANCELLED, False)
        self.types: list[str] = entry.options.get(CONF_TYPES, APPOINTMENT_TYPES)
        self.token_expires: datetime | None = None
        self._token_checked: datetime | None = None
        self._cancel_boundary: CALLBACK_TYPE | None = None

    async def _async_update_data(self) -> ZermeloData:
        start = dt_util.start_of_local_day()
        end = dt_util.start_of_local_day(start.date() + timedelta(days=DAYS_AHEAD))
        try:
            appointments = await self.async_fetch(start, end)
        except ZermeloAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except ZermeloError as err:
            raise UpdateFailed(str(err)) from err
        await self._async_check_token()
        self._schedule_boundary(appointments)
        return ZermeloData(start, end, appointments)

    async def async_fetch(self, start: datetime, end: datetime) -> list[Appointment]:
        """Afspraken van de gekozen soorten."""
        return [
            item
            for item in await self.client.appointments(self.user, start, end)
            # een soort die Zermelo later toevoegt valt onder 'other'
            if (item.type if item.type in APPOINTMENT_TYPES else "other") in self.types
        ]

    async def _async_check_token(self) -> None:
        """Eens per dag de vervaldatum; mislukken is niet erg."""
        now = dt_util.utcnow()
        if self._token_checked and now - self._token_checked < TOKEN_CHECK_INTERVAL:
            return
        try:
            _, self.token_expires = await self.client.token_info()
        except ZermeloError as err:
            _LOGGER.debug("Vervaldatum niet opgehaald: %s", err)
            return
        self._token_checked = now

    @callback
    def _schedule_boundary(self, appointments: list[Appointment]) -> None:
        """Werk de entiteiten bij zodra een les begint of eindigt."""
        self.cancel_boundary()
        now = dt_util.utcnow()
        moments = [
            moment
            for item in appointments
            for moment in (item.start, item.end)
            if moment > now
        ]
        if not moments:
            return

        @callback
        def _reached(_now: datetime) -> None:
            self._cancel_boundary = None
            self.async_update_listeners()
            self._schedule_boundary(self.data.appointments)

        self._cancel_boundary = async_track_point_in_time(
            self.hass, _reached, min(moments)
        )

    @callback
    def cancel_boundary(self) -> None:
        """Stop de timer."""
        if self._cancel_boundary:
            self._cancel_boundary()
            self._cancel_boundary = None

    def active(self) -> list[Appointment]:
        """Alles wat doorgaat."""
        return [item for item in self.data.appointments if not item.cancelled]

    def next_appointment(self) -> Appointment | None:
        """De eerstvolgende afspraak die nog moet beginnen."""
        now = dt_util.utcnow()
        return next((item for item in self.active() if item.start > now), None)

    def school_day(self) -> list[Appointment]:
        """De afspraken van vandaag, of na de laatste les die van de volgende lesdag."""
        now = dt_util.utcnow()
        days: dict = {}
        for item in self.active():
            days.setdefault(dt_util.as_local(item.start).date(), []).append(item)
        return next(
            (
                items
                for _, items in sorted(days.items())
                if max(item.end for item in items) > now
            ),
            [],
        )

    def changes(self) -> list[Appointment]:
        """Komende afspraken die gewijzigd zijn of vervallen."""
        now = dt_util.utcnow()
        return [
            item for item in self.data.appointments if item.changed and item.end > now
        ]
