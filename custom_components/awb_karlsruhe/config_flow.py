"""Einrichtung und Optionen."""

from __future__ import annotations

from datetime import date
import re
from typing import Any

from homeassistant.config_entries import (
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)
from homeassistant.util import dt as dt_util
import voluptuous as vol
from yarl import URL

from .api import Address, AwbAddressError, AwbClient, AwbError, create_ssl_context
from .const import (
    CONF_CALENDAR_URL,
    CONF_CITY,
    CONF_HOUSE_NUMBER,
    CONF_INTERVAL,
    CONF_NAME,
    CONF_START,
    CONF_STREET,
    CONF_SUFFIX,
    CONF_TYPES,
    DOMAIN,
)
from .coordinator import AwbConfigEntry
from .schedule import Collection, apply_settings, days_of_type

MAX_INTERVAL = 12
WEEKDAYS = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")


def _dropdown(values: list[str], custom: bool = False) -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=[
                SelectOptionDict(value=v, label=v.replace("\xa0", " ")) for v in values
            ],
            mode=SelectSelectorMode.DROPDOWN,
            custom_value=custom,
        )
    )


def _format_day(day: date) -> str:
    return f"{WEEKDAYS[day.weekday()]}, {day:%d.%m.%Y}"


class _WasteTypeSteps:
    """Schritte Abfalltypen -> Namen -> Rhythmus -> Starttermin für beide Dialoge."""

    _collections: list[Collection]
    _previous: dict[str, dict[str, Any]]
    _settings: dict[str, dict[str, Any]]

    async def _finish(self) -> ConfigFlowResult:
        raise NotImplementedError

    async def async_step_types(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Abfalltypen wählen."""
        errors = {}
        if user_input is not None:
            if user_input[CONF_TYPES]:
                self._settings = {
                    t: {CONF_INTERVAL: self._previous.get(t, {}).get(CONF_INTERVAL, 1)}
                    for t in user_input[CONF_TYPES]
                }
                return await self.async_step_names()
            errors[CONF_TYPES] = "no_types"
        found = {c.type for c in self._collections}
        types = sorted(found | self._previous.keys())
        default = list(self._previous) or types
        return self.async_show_form(
            step_id="types",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TYPES, default=default): SelectSelector(
                        SelectSelectorConfig(
                            options=types, multiple=True, mode=SelectSelectorMode.LIST
                        )
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_names(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Je Typ einen eigenen Namen vergeben; leer bedeutet Originalname."""
        if user_input is not None:
            for waste_type, config in self._settings.items():
                name = user_input.get(waste_type, "").strip()
                if name and name != waste_type:
                    config[CONF_NAME] = name
            return await self.async_step_intervals()
        schema = vol.Schema({vol.Optional(t): TextSelector() for t in self._settings})
        names = {t: self._previous.get(t, {}).get(CONF_NAME, t) for t in self._settings}
        return self.async_show_form(
            step_id="names",
            data_schema=self.add_suggested_values_to_schema(schema, names),
        )

    async def async_step_intervals(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Je Typ festlegen, jeder wievielte Termin zählt."""
        if user_input is not None:
            for waste_type, interval in user_input.items():
                self._settings[waste_type][CONF_INTERVAL] = int(interval)
            return await self.async_step_start()
        number = NumberSelector(
            NumberSelectorConfig(
                min=1, max=MAX_INTERVAL, step=1, mode=NumberSelectorMode.BOX
            )
        )
        return self.async_show_form(
            step_id="intervals",
            data_schema=vol.Schema(
                {
                    vol.Required(t, default=config[CONF_INTERVAL]): number
                    for t, config in self._settings.items()
                }
            ),
        )

    async def async_step_start(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Für "jeder n-te" den ersten zählenden Termin wählen."""
        if user_input is not None:
            for waste_type, start in user_input.items():
                self._settings[waste_type][CONF_START] = start
            return await self._finish()

        today = dt_util.now().date()
        schema = {}
        for waste_type, config in self._settings.items():
            interval = config[CONF_INTERVAL]
            days = [
                d for d in days_of_type(self._collections, waste_type) if d >= today
            ]
            if interval == 1:
                continue
            previous = self._previous.get(waste_type, {})
            if not days:
                # Zurzeit keine Termine bekannt: bisherigen Start behalten.
                config[CONF_START] = previous.get(CONF_START) or today.isoformat()
                continue
            default = days[0]
            if previous.get(CONF_INTERVAL) == interval:
                active = apply_settings(self._collections, {waste_type: previous})
                default = next((c.day for c in active if c.day >= today), default)
            choices = days[:interval]
            if default not in choices:
                default = choices[0]
            schema[vol.Required(waste_type, default=default.isoformat())] = (
                SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=d.isoformat(), label=_format_day(d))
                            for d in choices
                        ],
                        mode=SelectSelectorMode.LIST,
                    )
                )
            )
        if not schema:
            return await self._finish()
        return self.async_show_form(step_id="start", data_schema=vol.Schema(schema))


class AwbConfigFlow(_WasteTypeSteps, ConfigFlow, domain=DOMAIN):
    """Einrichtung eines Leerungsorts."""

    VERSION = 1

    def __init__(self) -> None:
        """Dialog anlegen."""
        self._client: AwbClient | None = None
        self._cities: list[str] = []
        self._streets: list[str] = []
        self._house_numbers: list[str] = []
        self._data: dict[str, Any] = {}
        self._collections = []
        self._previous = {}
        self._settings = {}

    async def _get_client(self) -> AwbClient:
        if self._client is None:
            context = await self.hass.async_add_executor_job(create_ssl_context)
            self._client = AwbClient(async_create_clientsession(self.hass), context)
        return self._client

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ort wählen."""
        client = await self._get_client()
        errors = {}
        if user_input is not None:
            try:
                self._streets = await client.get_streets(user_input[CONF_CITY])
            except AwbError:
                errors["base"] = "cannot_connect"
            else:
                self._data[CONF_CITY] = user_input[CONF_CITY]
                return await self.async_step_address()
        if not self._cities:
            try:
                self._cities = await client.get_cities()
            except AwbError:
                return self.async_abort(reason="cannot_connect")
        schema = vol.Schema({vol.Required(CONF_CITY): _dropdown(self._cities)})
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_address(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Straße und Hausnummer wählen."""
        errors = {}
        if user_input is not None:
            # Vorschläge des AWB enthalten den Zusatz mit, z. B. "12 a".
            number, suffix = re.fullmatch(
                r"\s*(\d*)\s*(.*?)\s*",
                user_input[CONF_HOUSE_NUMBER].replace("\xa0", " "),
            ).groups()
            suffix = user_input.get(CONF_SUFFIX, "").strip() or suffix
            address = Address(
                self._data[CONF_CITY], user_input[CONF_STREET], number, suffix
            )
            client = await self._get_client()
            try:
                url = await client.get_calendar_url(address)
                self._collections = await client.get_collections(url)
            except AwbAddressError as err:
                self._house_numbers = err.house_numbers
                errors[CONF_HOUSE_NUMBER] = (
                    "unknown_house_number" if err.house_numbers else "invalid_address"
                )
            except AwbError:
                errors["base"] = "cannot_connect"
            else:
                if not self._collections:
                    errors["base"] = "no_collections"
                else:
                    await self.async_set_unique_id(URL(url).query["StandortID"])
                    self._abort_if_unique_id_configured()
                    self._data |= {
                        CONF_STREET: address.street,
                        CONF_HOUSE_NUMBER: address.house_number,
                        CONF_SUFFIX: address.suffix,
                        CONF_CALENDAR_URL: url,
                    }
                    return await self.async_step_types()
        schema = vol.Schema(
            {
                vol.Required(CONF_STREET): _dropdown(self._streets),
                vol.Required(CONF_HOUSE_NUMBER): (
                    _dropdown(self._house_numbers, custom=True)
                    if self._house_numbers
                    else TextSelector()
                ),
                vol.Optional(CONF_SUFFIX): TextSelector(),
            }
        )
        return self.async_show_form(
            step_id="address",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def _finish(self) -> ConfigFlowResult:
        data = self._data
        number = f"{data[CONF_HOUSE_NUMBER]}{data[CONF_SUFFIX]}"
        title = f"{data[CONF_STREET]} {number}, {data[CONF_CITY]}".replace("\xa0", " ")
        return self.async_create_entry(
            title=title, data=data, options={CONF_TYPES: self._settings}
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: AwbConfigEntry) -> AwbOptionsFlow:
        """Optionsdialog."""
        return AwbOptionsFlow()


class AwbOptionsFlow(_WasteTypeSteps, OptionsFlowWithReload):
    """Abfalltypen und Rhythmus nachträglich ändern."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Bekannte Termine übernehmen."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="not_loaded")
        self._collections = self.config_entry.runtime_data.data
        self._previous = dict(self.config_entry.options[CONF_TYPES])
        self._settings = {}
        return await self.async_step_types()

    async def _finish(self) -> ConfigFlowResult:
        return self.async_create_entry(data={CONF_TYPES: self._settings})
