"""Einrichtung, Entitäten und Optionen in einer Home-Assistant-Instanz."""

from datetime import date, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.awb_karlsruhe.api import AwbAddressError, AwbError
from custom_components.awb_karlsruhe.const import DOMAIN
from custom_components.awb_karlsruhe.schedule import Collection

TZ = ZoneInfo("Europe/Berlin")
API = "custom_components.awb_karlsruhe.api.AwbClient"
URL = "https://waste.awb-landkreis-karlsruhe.de/x?StandortID=6"
REST = [date(2027, 1, 8) + timedelta(days=14 * i) for i in range(6)]
BIO = [d - timedelta(days=4) for d in REST]


def whole_day(waste_type, day):
    return Collection(waste_type, day, day + timedelta(days=1))


FEED = [
    *(whole_day("Restabfall", d) for d in REST),
    *(whole_day("Bio", d) for d in BIO),
    Collection(
        "Schadstoffe",
        datetime(2027, 1, 23, 11, tzinfo=TZ),
        datetime(2027, 1, 23, 13, tzinfo=TZ),
        "Marktplatz",
    ),
]


@pytest.fixture
async def awb(hass, freezer):
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to(datetime(2027, 1, 4, 12, tzinfo=TZ))
    with (
        patch(f"{API}.get_cities", return_value=["Bad\xa0Schönborn", "Bretten"]),
        patch(f"{API}.get_streets", return_value=["Ahornstr."]),
        patch(f"{API}.get_calendar_url", return_value=URL) as resolve,
        patch(f"{API}.get_collections", return_value=FEED) as fetch,
    ):
        yield resolve, fetch


async def step(hass, result, data, manager=None):
    manager = manager or hass.config_entries.flow
    result = await manager.async_configure(result["flow_id"], data)
    await hass.async_block_till_done()
    return result


async def to_types(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await step(hass, result, {"ort": "Bretten"})
    assert result["step_id"] == "address"
    return await step(hass, result, {"strasse": "Ahornstr.", "hausnummer": "1 a"})


async def set_up(hass, intervals, start=None, names=None):
    result = await to_types(hass)
    result = await step(hass, result, {"abfalltypen": list(intervals)})
    assert result["step_id"] == "names"
    result = await step(hass, result, names or {})
    assert result["step_id"] == "intervals"
    result = await step(hass, result, intervals)
    if start:
        assert result["step_id"] == "start"
        result = await step(hass, result, start)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    return result["result"]


def state_of(hass, platform):
    (state,) = hass.states.async_all(platform)
    return state


async def events(hass):
    entity = state_of(hass, "calendar").entity_id
    response = await hass.services.async_call(
        "calendar",
        "get_events",
        {
            "entity_id": entity,
            "start_date_time": "2027-01-01 00:00:00",
            "end_date_time": "2027-12-31 00:00:00",
        },
        blocking=True,
        return_response=True,
    )
    return [(e["summary"], e["start"][:10]) for e in response[entity]["events"]]


async def test_setup_filter_and_interval(hass, awb):
    entry = await set_up(
        hass, {"Restabfall": 2, "Schadstoffe": 1}, {"Restabfall": "2027-01-22"}
    )
    assert entry.title == "Ahornstr. 1a, Bretten"
    assert awb[0].call_args.args[0].suffix == "a"
    assert await events(hass) == [
        ("Restabfall", "2027-01-22"),
        ("Schadstoffe", "2027-01-23"),
        ("Restabfall", "2027-02-19"),
        ("Restabfall", "2027-03-19"),
    ]
    state = state_of(hass, "sensor")
    assert state.state == "Restabfall in 18 Tagen"


async def test_sensor_changes_at_midnight(hass, awb, freezer):
    await set_up(hass, {"Restabfall": 1})
    state = state_of(hass, "sensor")
    assert state.state == "Restabfall in 4 Tagen"
    assert state.attributes["tage"] == 4
    assert state.attributes["naechster_termin"] == "2027-01-08"
    assert state.attributes["typ"] == "Restabfall"
    for day, text in (
        (7, "Restabfall morgen"),
        (8, "Restabfall heute"),
        (9, "Restabfall in 13 Tagen"),
    ):
        freezer.move_to(datetime(2027, 1, day, 0, 0, 1, tzinfo=TZ))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert state_of(hass, "sensor").state == text


async def test_history_survives_restart(hass, awb, freezer):
    entry = await set_up(hass, {"Restabfall": 2}, {"Restabfall": "2027-01-08"})
    before = await events(hass)
    # Zwei Abholungen später liefert der Server die alten Termine nicht mehr.
    freezer.move_to(datetime(2027, 1, 23, 12, tzinfo=TZ))
    awb[1].return_value = [c for c in FEED if c.day > date(2027, 1, 23)]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert await events(hass) == before
    assert state_of(hass, "sensor").attributes["naechster_termin"] == "2027-02-05"


async def test_calendar_link_is_renewed(hass, awb):
    entry = await set_up(hass, {"Bio": 1})
    awb[0].return_value = URL + "&neu"
    awb[1].side_effect = [AwbError("abgelaufen"), FEED]
    await entry.runtime_data.async_refresh()
    assert entry.runtime_data.last_update_success
    assert entry.data["kalender_url"].endswith("&neu")


async def test_outage_and_removal(hass, awb):
    entry = await set_up(hass, {"Bio": 1})
    awb[0].side_effect = awb[1].side_effect = AwbError("aus")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert state_of(hass, "sensor").state == "unavailable"
    await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["reason"] == "not_loaded"
    await hass.config_entries.async_remove(entry.entry_id)
    assert not hass.states.async_all("calendar")


async def test_options(hass, awb):
    entry = await set_up(hass, {"Restabfall": 2}, {"Restabfall": "2027-01-22"})
    options = hass.config_entries.options
    result = await options.async_init(entry.entry_id)
    result = await step(hass, result, {"abfalltypen": []}, options)
    assert result["errors"] == {"abfalltypen": "no_types"}
    result = await step(hass, result, {"abfalltypen": ["Bio", "Restabfall"]}, options)
    result = await step(hass, result, {}, options)
    result = await step(hass, result, {"Bio": 1, "Restabfall": 2}, options)
    assert result["step_id"] == "start"
    (key,) = result["data_schema"].schema
    assert key == "Restabfall"
    assert key.default() == "2027-01-22"  # bisheriger Rhythmus vorausgewählt
    result = await step(hass, result, {"Restabfall": "2027-01-08"}, options)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    found = await events(hass)
    assert ("Bio", "2027-01-04") in found
    assert ("Restabfall", "2027-01-08") in found
    assert ("Restabfall", "2027-01-22") not in found


async def test_custom_names(hass, awb):
    entry = await set_up(
        hass,
        {"Restabfall": 2, "Bio": 1},
        {"Restabfall": "2027-01-22"},
        {"Restabfall": " Graue Tonne ", "Bio": "Bio"},
    )
    assert entry.options["abfalltypen"]["Restabfall"]["name"] == "Graue Tonne"
    assert "name" not in entry.options["abfalltypen"]["Bio"]
    found = await events(hass)
    assert ("Graue Tonne", "2027-01-22") in found
    assert {name for name, _ in found} == {"Graue Tonne", "Bio"}
    attributes = state_of(hass, "sensor").attributes
    assert attributes["termine_je_typ"]["Graue Tonne"] == "2027-01-22"

    async def change(names):
        options = hass.config_entries.options
        types = ["Restabfall"]
        result = await options.async_init(entry.entry_id)
        result = await step(hass, result, {"abfalltypen": types}, options)
        (key,) = result["data_schema"].schema
        suggested = key.description["suggested_value"]
        result = await step(hass, result, names, options)
        result = await step(hass, result, {"Restabfall": 2}, options)
        (key,) = result["data_schema"].schema
        assert key.default() == "2027-01-22"  # Umbenennen ändert den Rhythmus nicht
        await step(hass, result, {"Restabfall": key.default()}, options)
        return suggested

    assert await change({"Restabfall": "Restmüll"}) == "Graue Tonne"
    assert state_of(hass, "sensor").state == "Restmüll in 18 Tagen"
    # Geleertes Feld stellt den Namen des AWB wieder her.
    assert await change({}) == "Restmüll"
    assert state_of(hass, "sensor").state == "Restabfall in 18 Tagen"


async def test_flow_errors_and_duplicate(hass, awb):
    awb[0].side_effect = AwbAddressError("falsch", ["1", "3\xa0a"])
    result = await to_types(hass)
    assert result["errors"] == {"hausnummer": "unknown_house_number"}
    awb[0].side_effect = AwbError("aus")
    address = {"strasse": "Ahornstr.", "hausnummer": "3\xa0a"}
    result = await step(hass, result, address)
    assert result["errors"] == {"base": "cannot_connect"}
    awb[0].side_effect = None
    result = await step(hass, result, address)
    assert result["step_id"] == "types"
    assert awb[0].call_args.args[0].house_number == "3"
    assert awb[0].call_args.args[0].suffix == "a"
    result = await step(hass, result, {"abfalltypen": ["Bio"]})
    result = await step(hass, result, {})
    await step(hass, result, {"Bio": 1})
    assert (await to_types(hass))["reason"] == "already_configured"
