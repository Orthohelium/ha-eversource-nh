"""Constants for Eversource NH Electric Rates."""

DOMAIN = "eversource_nh"

_BASE = (
    "https://www.eversource.com/residential/account-billing/manage-bill/"
    "about-your-bill/rates-tariffs"
)
DELIVERY_URL = f"{_BASE}/electric-delivery-rates/nh"
SUPPLY_URL = f"{_BASE}/electric-supply-rates/nh"

CONF_SUPPLIER = "supplier"
CONF_CUSTOM_SUPPLY = "custom_supply_rate"
CONF_CUSTOM_DELIVERY = "custom_delivery_rate"

SUPPLIER_EVERSOURCE = "eversource"
SUPPLIER_OTHER = "other"

SOURCE_LIVE = "eversource_website"
SOURCE_FILE = "rate_file"
SOURCE_MANUAL = "manual"
SOURCES = [SOURCE_LIVE, SOURCE_FILE, SOURCE_MANUAL]

COMPONENTS = (
    "distribution",
    "regulatory_reconciliation",
    "pole_plant",
    "transmission",
    "stranded_cost",
    "system_benefits",
    "other",
)

ISSUE_STALE = "rates_stale"
