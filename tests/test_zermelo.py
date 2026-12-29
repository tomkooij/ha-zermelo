"""Tests tegen een nagebootste Zermelo-API, met data in de vorm van de echte."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.zermelo.api import normalize_school
from custom_components.zermelo.const import DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType

BASE = "https://testschool.zportal.nl/api/v3"
TZ = ZoneInfo("Europe/Amsterdam")
# maandag 7 december 2026, 07:00
NOW = datetime(2026, 12, 7, 7, 0, tzinfo=TZ)


def row(id_, day, start, end, **extra):
    """Afspraak zoals Zermelo hem stuurt."""

    def stamp(clock):
        hour, minute = map(int, clock.split(":"))
        return int(datetime(2026, 12, day, hour, minute, tzinfo=TZ).timestamp())

    return {
        "id": id_, "start": stamp(start), "end": stamp(end), "type": "lesson",
        "startTimeSlotName": "1", "endTimeSlotName": "2", "subjects": ["na"],
        "teachers": ["abc"], "groups": ["3.na3d"], "locations": ["b13"],
        "valid": True, "cancelled": False, "hidden": False, "modified": False,
        "moved": False, "changeDescription": "", "remark": "", "schedulerRemark": "",
    } | extra


ROWS = [
    row(3, 8, "10:00", "11:20", groups=["6.na2"]),
    row(1, 7, "08:30", "09:10"),
    row(2, 7, "12:45", "14:05", groups=["6.na2"]),
    row(4, 8, "08:30", "09:10", cancelled=True, changeDescription="Les vervalt"),
    row(5, 8, "08:30", "09:10", valid=False),
    row(6, 8, "07:00", "07:30", hidden=True),
    row(7, 9, "09:00", "09:40", type="activity", subjects=["Act"], groups=None,
        schedulerRemark="Taakbeleid"),
]


def reply(rows, status=200, **extra):
    """De verpakking van Zermelo."""
    return {"response": {"status": status, "data": rows, "totalRows": len(rows or []), **extra}}


def mock_api(mock, rows=ROWS, user="abc"):
    """Alle eindpunten."""
    mock.clear_requests()
    mock.get(f"{BASE}/appointments", json=reply(rows))
    mock.get(f"{BASE}/tokens/~current", json=reply([{"user": user, "expires": 1830000000}]))
    mock.post(f"{BASE}/oauth/token", json={"access_token": "nieuwtoken"})


@pytest.fixture
async def entry(hass, aioclient_mock, freezer):
    """Een werkende koppeling op maandagochtend."""
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(NOW)
    mock_api(aioclient_mock)
    item = MockConfigEntry(
        domain=DOMAIN, title="Rooster abc", unique_id="testschool_abc",
        data={"school": "testschool", "token": "tok1", "user": "~me", "own_code": "abc"},
    )
    item.add_to_hass(hass)
    assert await hass.config_entries.async_setup(item.entry_id)
    await hass.async_block_till_done()
    return item


def state(hass, entry, key):
    """Status via unique_id, los van de taal van de namen."""
    from homeassistant.helpers import entity_registry as er

    platform = "calendar" if key == "schedule" else "sensor"
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{key}")
    return hass.states.get(entity_id)


async def events(hass, entry, start, end):
    """Agenda opvragen zoals een automatisering dat doet."""
    entity_id = state(hass, entry, "schedule").entity_id
    result = await hass.services.async_call(
        "calendar", "get_events",
        {"entity_id": entity_id, "start_date_time": start, "end_date_time": end},
        blocking=True, return_response=True,
    )
    return result[entity_id]["events"]


@pytest.mark.parametrize(
    ("value", "expected"),
    [("school", "school"), (" https://My-School.zportal.nl/app ", "my-school"),
     ("evil.com", None), ("evil.com/x", None), ("a@b", None), ("", None)],
)
def test_normalize_school(value, expected):
    """Het token kan nooit naar een andere host."""
    assert normalize_school(value) == expected


async def test_sensors(hass, entry, aioclient_mock):
    """Vervallen, verborgen en oude versies tellen niet mee."""
    first = state(hass, entry, "next_appointment")
    assert first.state == "na 3.na3d"
    assert first.attributes["locations"] == ["b13"]
    start = state(hass, entry, "day_start")
    assert start.state == "2026-12-07T07:30:00+00:00"
    assert [i["summary"] for i in start.attributes["lessons"]] == ["na 3.na3d", "na 6.na2"]
    assert state(hass, entry, "day_end").state == "2026-12-07T13:05:00+00:00"
    changes = state(hass, entry, "changes")
    assert changes.state == "1"
    assert changes.attributes["changes"][0]["change"] == "Les vervalt"
    assert changes.attributes["unit_of_measurement"] == "wijzigingen"
    assert state(hass, entry, "token_expires").state.startswith("2027-")
    call = aioclient_mock.mock_calls[0]
    assert call[3]["Authorization"] == "Bearer tok1"
    assert "tok1" not in str(call[1])


async def test_day_rolls_over(hass, entry, aioclient_mock, freezer):
    """Na de laatste les tonen de sensoren meteen de volgende lesdag, zonder nieuw verzoek."""
    before = aioclient_mock.call_count
    for clock in ((8, 30), (9, 10), (12, 45), (14, 5)):
        freezer.move_to(NOW.replace(hour=clock[0], minute=clock[1], second=1))
        # alleen de lesgrens-timer; de verversing zelf staat hieronder apart
        entry.runtime_data.update_interval = None
        entry.runtime_data._async_unsub_refresh()  # noqa: SLF001
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        if clock == (8, 30):
            assert state(hass, entry, "next_appointment").state == "na 6.na2"
            assert state(hass, entry, "schedule").state == "on"
    assert aioclient_mock.call_count == before
    # dinsdag: het eerste uur vervalt, dus 10:00
    start = state(hass, entry, "day_start")
    assert start.state == "2026-12-08T09:00:00+00:00"
    assert [i["summary"] for i in start.attributes["lessons"]] == ["na 6.na2"]


async def test_calendar(hass, entry, aioclient_mock):
    """Agenda, met en zonder vervallen lessen."""
    found = await events(hass, entry, "2026-12-08 00:00:00", "2026-12-10 00:00:00")
    assert [e["summary"] for e in found] == ["na 6.na2", "Taakbeleid"]
    assert found[0]["location"] == "b13"

    hass.config_entries.async_update_entry(
        entry, options={"show_cancelled": True, "types": ["lesson"]}
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    found = await events(hass, entry, "2026-12-08 00:00:00", "2026-12-10 00:00:00")
    assert [e["summary"] for e in found] == ["Vervalt: na 3.na3d", "na 6.na2"]


async def test_calendar_outside_window(hass, entry, aioclient_mock):
    """Een andere maand wordt apart opgehaald."""
    before = aioclient_mock.call_count
    await events(hass, entry, "2026-10-01 00:00:00", "2026-10-08 00:00:00")
    assert aioclient_mock.call_count == before + 1


@pytest.mark.parametrize(
    "answer",
    [{"json": reply(None)}, {"json": reply(ROWS, totalRows=99)}, {"json": reply([], status=500)},
     {"status": 502, "text": "<html>"}, {"exc": TimeoutError}],
)
async def test_outage_is_not_a_day_off(hass, entry, aioclient_mock, answer):
    """Een storing maakt sensoren onbeschikbaar in plaats van leeg, en herstelt."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/appointments", **answer)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert state(hass, entry, "day_start").state == "unavailable"
    mock_api(aioclient_mock)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert state(hass, entry, "day_start").state != "unavailable"


async def test_expired_token_reauth(hass, entry, aioclient_mock):
    """401 vraagt om een nieuwe koppelcode; een ander account wordt geweigerd."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/appointments", json=reply(None, status=401), status=401)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]
    flow_id = flows[0]["flow_id"]

    mock_api(aioclient_mock)
    result = await hass.config_entries.flow.async_configure(flow_id, {"credential": "123 456 789 012"})
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "reauth_successful")
    await hass.async_block_till_done()
    assert entry.data["token"] == "nieuwtoken"
    assert entry.state is ConfigEntryState.LOADED

    result = await entry.start_reauth_flow(hass)
    mock_api(aioclient_mock, user="xyz")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"credential": "token"})
    assert result["reason"] == "wrong_account"


async def test_config_flow_reuses_code(hass, aioclient_mock):
    """Fout in de gebruiker: de koppelcode wordt niet een tweede keer ingewisseld."""
    mock_api(aioclient_mock)
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{BASE}/oauth/token", json={"access_token": "nieuwtoken"})
    aioclient_mock.get(f"{BASE}/tokens/~current", json=reply(None, status=403), status=403)
    aioclient_mock.get(f"{BASE}/users/~me", json=reply([{"code": "abc"}]))
    aioclient_mock.get(f"{BASE}/appointments", json=reply(None, status=403), status=403)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    data = {"school": "https://TestSchool.zportal.nl", "credential": "123456789012", "user": "2020001"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result["errors"] == {"base": "no_permission"}

    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{BASE}/oauth/token", status=400, json={})
    aioclient_mock.get(f"{BASE}/tokens/~current", json=reply([{"user": "abc", "expires": 0}]))
    aioclient_mock.get(f"{BASE}/appointments", json=reply(ROWS))
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"school": "testschool", "credential": "123456789012"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Rooster abc"
    assert result["data"] == {
        "school": "testschool", "token": "nieuwtoken", "user": "~me", "own_code": "abc",
    }
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("status", "error"),
    [(400, {"credential": "invalid_auth"}), (404, {"base": "unknown_school"}),
     (503, {"base": "cannot_connect"})],
)
async def test_config_flow_errors(hass, aioclient_mock, status, error):
    """Duidelijke fouten bij een verkeerde code of school."""
    aioclient_mock.post(f"{BASE}/oauth/token", status=status, text="<html>")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"school": "testschool", "credential": "123456789012"}
    )
    assert result["errors"] == error


async def test_options_and_unload(hass, entry):
    """Opties opslaan en netjes afsluiten."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"show_cancelled": True, "types": ["lesson", "exam"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.runtime_data.show_cancelled is True
    assert await hass.config_entries.async_unload(entry.entry_id)
