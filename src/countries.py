"""Country identifiers shared by the API, registry and training commands."""
from typing import Literal

Country = Literal["ecuador", "usa", "canada"]
COUNTRY_NAMES = {"ecuador": "Ecuador", "usa": "USA", "canada": "Canadá"}
REGISTRY_PREFIXES = {"usa": "US", "canada": "CA"}
US_STATES = frozenset(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV "
    "NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split()
)
# Canada Post province and territory abbreviations.
CANADA_JURISDICTIONS = {
    "AB": "Alberta", "BC": "British Columbia", "MB": "Manitoba", "NB": "New Brunswick",
    "NL": "Newfoundland and Labrador", "NS": "Nova Scotia", "NT": "Northwest Territories",
    "NU": "Nunavut", "ON": "Ontario", "PE": "Prince Edward Island", "QC": "Québec",
    "SK": "Saskatchewan", "YT": "Yukon",
}
