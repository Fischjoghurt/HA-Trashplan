"""Client für den ATHOS-Onlineservice des AWB Landkreis Karlsruhe."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
import re
import ssl
from zoneinfo import ZoneInfo

import aiohttp
import certifi
from yarl import URL

from .schedule import Collection, sort_collections

BASE_URL = URL(
    "https://waste.awb-landkreis-karlsruhe.de"
    "/WasteManagementKarlsruheHaushalteBlank/WasteManagementServlet"
)
TIMEOUT = aiohttp.ClientTimeout(total=30)
CA_FILE = Path(__file__).parent / "globalsign_gcc_r46_dv_tls_ca_2025.pem"

_CONTAINER = re.compile(r"\s+(\d+-Rad\b.*|\d+-w(oe|ö)chentl\..*)$")
_PRIVATE = re.compile(r"\s*\(privat\)")


class AwbError(Exception):
    """Der AWB-Server ist nicht erreichbar oder antwortet unerwartet."""


class AwbAddressError(AwbError):
    """Die Adresse wurde abgelehnt; ggf. mit gültigen Hausnummern."""

    def __init__(self, message: str, house_numbers: list[str] | None = None) -> None:
        """Fehler anlegen."""
        super().__init__(message)
        self.house_numbers = house_numbers or []


@dataclass
class Address:
    """Leerungsort."""

    city: str
    street: str
    house_number: str
    suffix: str = ""


@dataclass
class _Page(HTMLParser):
    """Formularfelder, Auswahllisten und Texte einer ATHOS-Seite."""

    fields: dict[str, str] = field(default_factory=dict)
    options: dict[str, list[str]] = field(default_factory=dict)
    texts: dict[str, str] = field(default_factory=dict)
    radios: dict[str, list[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__init__()
        self._select: str | None = None
        self._text_id: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key: value or "" for key, value in attrs}
        name, value = attributes.get("name", ""), attributes.get("value", "")
        if tag == "input" and name:
            if attributes.get("type", "").lower() in ("radio", "checkbox"):
                self.radios.setdefault(name, []).append(value)
                if "checked" not in attributes:
                    return
            self.fields[name] = value
        elif tag == "select":
            self._select = name
            self.options[name] = []
            self.fields[name] = ""
        elif tag == "option" and self._select is not None:
            if value:
                self.options[self._select].append(value)
            if "selected" in attributes:
                self.fields[self._select] = value
        elif tag == "p":
            self._text_id = attributes.get("id")

    def handle_endtag(self, tag: str) -> None:
        if tag == "select":
            self._select = None
        elif tag == "p":
            self._text_id = None

    def handle_data(self, data: str) -> None:
        if self._text_id:
            self.texts[self._text_id] = self.texts.get(self._text_id, "") + data


def _parse_page(html: str) -> _Page:
    page = _Page()
    page.feed(html)
    return page


def create_ssl_context() -> ssl.SSLContext:
    """TLS-Kontext mit dem Zwischenzertifikat, das der AWB-Server nicht mitsendet.

    Der Server schickt ein falsches Zwischenzertifikat (OV statt DV). Browser
    laden das richtige nach, Python nicht. Liest Dateien, also im Executor nutzen.
    """
    context = ssl.create_default_context(cafile=certifi.where())
    context.load_verify_locations(CA_FILE)
    return context


class AwbClient:
    """Zugriff auf Adressauswahl und Terminkalender."""

    def __init__(
        self, session: aiohttp.ClientSession, ssl_context: ssl.SSLContext
    ) -> None:
        """Client anlegen; die Session darf mit niemandem geteilt werden (Cookies)."""
        self._session = session
        self._ssl = ssl_context

    async def _request(
        self, method: str, url: URL, data: Mapping[str, str] | None = None
    ) -> str:
        body = None
        if data is not None:
            body = aiohttp.FormData(default_to_multipart=True)
            for key, value in data.items():
                body.add_field(key, value)
        try:
            async with self._session.request(
                method, url, data=body, ssl=self._ssl, timeout=TIMEOUT
            ) as response:
                response.raise_for_status()
                return await response.text(encoding="utf-8")
        except (TimeoutError, aiohttp.ClientError, UnicodeError) as err:
            raise AwbError(f"AWB-Abruf fehlgeschlagen: {err!r}") from err

    async def _start(self) -> _Page:
        self._session.cookie_jar.clear()
        url = BASE_URL.with_query(
            SubmitAction="wasteDisposalServices", InFrameMode="TRUE"
        )
        page = _parse_page(await self._request("GET", url))
        if not page.options.get("Ort"):
            raise AwbError("Die AWB-Seite enthält keine Ortsauswahl")
        return page

    async def _submit(self, page: _Page, action: str, **changes: str) -> _Page:
        data = {**page.fields, **changes, "SubmitAction": action}
        return _parse_page(await self._request("POST", BASE_URL, data))

    async def _select_city(self, city: str) -> _Page:
        page = await self._submit(await self._start(), "CITYCHANGED", Ort=city)
        if not page.options.get("Strasse"):
            raise AwbError(f"Keine Straßen für {city} erhalten")
        return page

    async def get_cities(self) -> list[str]:
        """Alle Orte."""
        return (await self._start()).options["Ort"]

    async def get_streets(self, city: str) -> list[str]:
        """Alle Straßen eines Orts."""
        return (await self._select_city(city)).options["Strasse"]

    async def get_calendar_url(self, address: Address) -> str:
        """Adresse auflösen und den Link des Kalenderabos liefern."""
        page = await self._select_city(address.city)
        # Am Jahresende kann ein Jahr schon oder noch ohne Termine sein.
        years = list(
            dict.fromkeys(
                [page.fields.get("Zeitraum", ""), *page.radios.get("Zeitraum", [])]
            )
        )
        message = ""
        for index, year in enumerate(years):
            if index:
                page = await self._select_city(address.city)
            result = await self._submit(
                page,
                "forward",
                Ort=address.city,
                Strasse=address.street,
                Hausnummer=address.house_number,
                Hausnummerzusatz=address.suffix,
                Zeitraum=year,
            )
            if link := result.texts.get("ICalAboLink_Stage", "").strip():
                url = URL(link.replace(" ", "%20"), encoded=True)
                if url.scheme != "https" or url.host != BASE_URL.host:
                    raise AwbError("Unerwarteter Kalenderlink")
                return str(url)
            if numbers := result.options.get("Hausnummernwahl"):
                raise AwbAddressError("Hausnummer nicht gefunden", numbers)
            message = message or result.texts.get("informationItemsText_1", "").strip()
        if message:
            raise AwbAddressError(message)
        raise AwbError("Die AWB-Seite enthält keinen Kalenderlink")

    async def get_collections(self, calendar_url: str) -> list[Collection]:
        """Kommende Termine aus dem Kalenderabo lesen."""
        return parse_calendar(
            await self._request("GET", URL(calendar_url, encoded=True))
        )


def clean_type(summary: str) -> str:
    """ "Restabfall (privat) 2-Rad 02-woechentl." -> "Restabfall"."""
    name = _PRIVATE.sub("", _CONTAINER.sub("", summary.strip()))
    return name.strip() or summary.strip()


def _parse_time(value: str) -> date | datetime:
    if len(value) == 8:
        return datetime.strptime(value, "%Y%m%d").date()
    if value.endswith("Z"):
        return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(
            tzinfo=ZoneInfo("UTC")
        )
    return datetime.strptime(value, "%Y%m%dT%H%M%S").replace(
        tzinfo=ZoneInfo("Europe/Berlin")
    )


def _unescape(value: str) -> str:
    return re.sub(r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], value).strip()


def parse_calendar(text: str) -> list[Collection]:
    """Termine aus der iCal-Datei des AWB lesen."""
    if "BEGIN:VCALENDAR" not in text:
        # Bei ungültigem Standort kommt XML mit Status 200.
        raise AwbError("Die Antwort des AWB ist kein Kalender")
    result: list[Collection] = []
    event: dict[str, str] | None = None
    in_alarm = False
    for line in re.sub(r"\r?\n[ \t]", "", text).splitlines():
        if line == "BEGIN:VEVENT":
            event = {}
        elif line in ("BEGIN:VALARM", "END:VALARM"):
            in_alarm = line == "BEGIN:VALARM"
        elif line == "END:VEVENT" and event is not None:
            try:
                start = _parse_time(event["DTSTART"])
                end = (
                    _parse_time(event["DTEND"])
                    if "DTEND" in event
                    else start + timedelta(days=1)
                )
                summary = _unescape(event["SUMMARY"])
            except (KeyError, ValueError) as err:
                raise AwbError(f"Ungültiger Termin im Kalender: {err!r}") from err
            location = _unescape(event.get("LOCATION", ""))
            result.append(Collection(clean_type(summary), start, end, location))
            event = None
        elif event is not None and not in_alarm and ":" in line:
            head, value = line.split(":", 1)
            name = head.partition(";")[0]
            event[name] = value
    return sort_collections(result)
