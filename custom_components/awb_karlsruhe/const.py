"""Konstanten der AWB-Integration."""

from datetime import timedelta

DOMAIN = "awb_karlsruhe"

CONF_CITY = "ort"
CONF_STREET = "strasse"
CONF_HOUSE_NUMBER = "hausnummer"
CONF_SUFFIX = "hausnummerzusatz"
CONF_CALENDAR_URL = "kalender_url"

# Optionen: {CONF_TYPES: {"Restabfall": {CONF_INTERVAL: 2, CONF_START: "2027-01-08",
#                                       CONF_NAME: "Graue Tonne"}}}
CONF_TYPES = "abfalltypen"
CONF_INTERVAL = "intervall"
CONF_START = "start"
CONF_NAME = "name"

UPDATE_INTERVAL = timedelta(hours=12)
