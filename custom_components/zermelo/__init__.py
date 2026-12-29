"""Zermelo-rooster in Home Assistant."""

from __future__ import annotations

from aiohttp import DummyCookieJar

from homeassistant.const import CONF_TOKEN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import ZermeloClient
from .const import CONF_SCHOOL
from .coordinator import ZermeloConfigEntry, ZermeloCoordinator

PLATFORMS = [Platform.CALENDAR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ZermeloConfigEntry) -> bool:
    """Zet één rooster op."""
    # Zonder cookies: Zermelo zet een sessiecookie dat we niet willen meesturen.
    session = async_create_clientsession(hass, cookie_jar=DummyCookieJar())
    client = ZermeloClient(session, entry.data[CONF_SCHOOL], entry.data[CONF_TOKEN])
    coordinator = ZermeloCoordinator(hass, entry, client)
    entry.async_on_unload(coordinator.cancel_boundary)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ZermeloConfigEntry) -> bool:
    """Haal het rooster weg."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
