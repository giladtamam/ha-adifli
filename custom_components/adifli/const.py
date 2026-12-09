"""Constants for the Adifli integration."""

from datetime import timedelta

DOMAIN = "adifli"

API_URL = "https://api.adifli.co.il"

CONF_ACCOUNT_ID = "account_id"
CONF_LISTS = "lists"
CONF_HOUSEHOLD_ID = "household_id"
CONF_LIST_ID = "list_id"

# Items change when someone edits the list; prices change a few times a day.
ITEMS_INTERVAL = timedelta(minutes=1)
PRICES_INTERVAL = timedelta(minutes=15)
# Price reads that may fail in a row before the price sensors go unavailable.
PRICE_MISSES_ALLOWED = 2
# The catalog search has a paid fallback: the card may ask this often.
SEARCHES_A_MINUTE = 20
