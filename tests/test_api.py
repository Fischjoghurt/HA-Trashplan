from datetime import date, datetime
from zoneinfo import ZoneInfo

from homeassistant.helpers.aiohttp_client import async_create_clientsession
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMockResponse,
)

from custom_components.awb_karlsruhe.api import (
    BASE_URL,
    Address,
    AwbAddressError,
    AwbClient,
    AwbError,
    clean_type,
    create_ssl_context,
    parse_calendar,
)

FEED = """BEGIN:VCALENDAR
BEGIN:VTIMEZONE
BEGIN:STANDARD
DTSTART:19701025T030000
END:STANDARD
END:VTIMEZONE
BEGIN:VEVENT
DTSTART;VALUE=DATE:20270108
DTEND;VALUE=DATE:20270109
LOCATION;LANGUAGE=de:Ahornstr. 1\\, 75015 Bretten
SUMMARY;LANGUAGE=de:Restabfall (privat) 2-Rad 02-woechentl.
BEGIN:VALARM
DESCRIPTION;LANGUAGE=de:Restabfall (privat) 2-Rad 02-woechentl.
END:VALARM
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=Europe/Berlin:20270123T110000
DTEND;TZID=Europe/Berlin:20270123T130000
LOCATION;LANGUAGE=de:Pforzheimer Str. 80\\, 75015
  Bretten
SUMMARY;LANGUAGE=de:Mobile Schadstoffsammlung 
END:VEVENT
END:VCALENDAR
""".replace("\n", "\r\n")

LINK = f"{str(BASE_URL).replace('WasteManagementServlet', 'WasteManagementServiceServlet')}?StandortID=6&amp;Fra=WG;RP"
START = """<INPUT NAME="SessionId" VALUE="abc" TYPE="HIDDEN">
<INPUT NAME="Zeitraum" VALUE="Jahres&uuml;bersicht 2026" TYPE="RADIO" CHECKED>
<INPUT NAME="Zeitraum" VALUE="Jahres&uuml;bersicht 2027" TYPE="RADIO">
<SELECT NAME="Ort"><OPTION VALUE="" SELECTED></OPTION>
<OPTION VALUE="Bad&nbsp;Sch&ouml;nborn">x</OPTION><OPTION VALUE="Bretten">x</OPTION></SELECT>
<SELECT NAME="Strasse"><OPTION VALUE=""></OPTION>{}</SELECT>"""
CITY = START.format('<OPTION VALUE="Ahornstr.">x</OPTION>')
RESULT = f'<P ID="ICalAboLink_Stage">{LINK}</P>'


@pytest.fixture
def client(hass, aioclient_mock):
    return AwbClient(async_create_clientsession(hass), create_ssl_context())


def replies(aioclient_mock, *pages):
    queue = list(pages)

    async def answer(method, url, data):
        return AiohttpClientMockResponse(method, url, text=queue.pop(0))

    aioclient_mock.get(
        BASE_URL.with_query(SubmitAction="wasteDisposalServices", InFrameMode="TRUE"),
        text=START.format(""),
    )
    aioclient_mock.post(BASE_URL, side_effect=answer)


def test_parse_calendar():
    tz = ZoneInfo("Europe/Berlin")
    first, second = parse_calendar(FEED)
    assert (first.type, first.start, first.end) == (
        "Restabfall",
        date(2027, 1, 8),
        date(2027, 1, 9),
    )
    assert first.location == "Ahornstr. 1, 75015 Bretten"
    assert second.type == "Mobile Schadstoffsammlung"
    assert second.start == datetime(2027, 1, 23, 11, tzinfo=tz)
    assert second.location == "Pforzheimer Str. 80, 75015 Bretten"


def test_parse_calendar_rejects_xml_error():
    with pytest.raises(AwbError):
        parse_calendar("<XML>Ungültiger Standort</XML>")


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("Bio(privat) 2-Rad 02-woechentl.", "Bio"),
        ("Wertstoff (privat) 4-Rad 01-woechentl.", "Wertstoff"),
        ("Restabfall (gewerblich) 4-Rad 01-wöchentl.", "Restabfall (gewerblich)"),
        ("Mobile Schadstoffsammlung ", "Mobile Schadstoffsammlung"),
    ],
)
def test_clean_type(raw, clean):
    assert clean_type(raw) == clean


async def test_cities_and_streets(client, aioclient_mock):
    replies(aioclient_mock, CITY)
    assert await client.get_cities() == ["Bad\xa0Schönborn", "Bretten"]
    assert await client.get_streets("Bretten") == ["Ahornstr."]


async def test_calendar_url(client, aioclient_mock):
    replies(aioclient_mock, CITY, RESULT)
    url = await client.get_calendar_url(Address("Bretten", "Ahornstr.", "1"))
    assert url.endswith("?StandortID=6&Fra=WG;RP")


async def test_calendar_url_tries_other_year(client, aioclient_mock):
    error = '<P ID="informationItemsText_1">Keine Termine</P>'
    replies(aioclient_mock, CITY, error, CITY, RESULT)
    assert await client.get_calendar_url(Address("Bretten", "Ahornstr.", "1"))


async def test_unknown_house_number(client, aioclient_mock):
    page = '<SELECT NAME="Hausnummernwahl"><OPTION VALUE="1&nbsp;a">x</OPTION></SELECT>'
    replies(aioclient_mock, CITY, page)
    with pytest.raises(AwbAddressError) as err:
        await client.get_calendar_url(Address("Bretten", "Ahornstr.", "9"))
    assert err.value.house_numbers == ["1\xa0a"]


async def test_foreign_link_is_rejected(client, aioclient_mock):
    replies(aioclient_mock, CITY, '<P ID="ICalAboLink_Stage">https://example.com/</P>')
    with pytest.raises(AwbError):
        await client.get_calendar_url(Address("Bretten", "Ahornstr.", "1"))


async def test_server_error(client, aioclient_mock):
    aioclient_mock.get("https://x.test/", status=500)
    with pytest.raises(AwbError):
        await client.get_collections("https://x.test/")
