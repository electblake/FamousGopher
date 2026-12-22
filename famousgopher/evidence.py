"""Compare profile evidence without changing the source values."""
import re
from calendar import month_abbr, month_name
from decimal import Decimal

from .performer_fields import PERFORMER_FIELDS, performer_value

MULTI_VALUE_FIELDS = {"jobTitle", "alias_list", "Alternative names", "Aliases", "Occupations", "Agencies",
                      "Countries of citizenship"}
DATE_FIELDS = {"birthDate", "deathDate", "Birth date", "Death date", "Career start", "Career end", "Born", "Died"}
MONTHS = {name.casefold(): number for names in (month_name, month_abbr)
          for number, name in enumerate(names) if name}
NAMED_DATE = re.compile(r"([A-Za-z]+)\s+(?:(\d{1,2}),?\s+)?(\d{4})")
DAY_FIRST = re.compile(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})")
ISO_DATE = re.compile(r"(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?")
MEASURE = re.compile(r"(\d+(?:\.\d+)?)\s*(cm|m|in|kg|lb|lbs|pounds?)", re.IGNORECASE)
FEET_INCHES = re.compile(r"(\d+)\s*(?:ft|['′])\s*(\d+(?:\.\d+)?)\s*(?:in|[″\u0022])?",
                         re.IGNORECASE)
UNITS = {
    "cm": Decimal(1), "m": Decimal(100), "in": Decimal("2.54"),
    "kg": Decimal(1), "lb": Decimal("0.45359237"), "lbs": Decimal("0.45359237"),
    "pound": Decimal("0.45359237"), "pounds": Decimal("0.45359237"),
}
LENGTH_FIELDS = {"Height", "Penis length"}
WEIGHT_FIELDS = {"Weight"}


def iso_date(year, month=None, day=None):
    parts = [year]
    if month:
        parts.append(f"{int(month):02d}")
    if day:
        parts.append(f"{int(day):02d}")
    return "-".join(parts)


def normalized(field, value):
    value = performer_value(field, value)
    field = PERFORMER_FIELDS.get(field, field)
    if isinstance(value, list):
        return [normalized(field, item) for item in value]
    if not isinstance(value, str):
        return value
    text = " ".join(value.split())
    if field in DATE_FIELDS:
        if match := ISO_DATE.fullmatch(text):
            return iso_date(*match.groups())
        if (match := NAMED_DATE.fullmatch(text)) and match[1].casefold() in MONTHS:
            return iso_date(match[3], MONTHS[match[1].casefold()], match[2])
        if (match := DAY_FIRST.fullmatch(text)) and match[2].casefold() in MONTHS:
            return iso_date(match[3], MONTHS[match[2].casefold()], match[1])
    if field in LENGTH_FIELDS or field in WEIGHT_FIELDS:
        if field in LENGTH_FIELDS and (match := FEET_INCHES.fullmatch(text)):
            quantity = (Decimal(match[1]) * 12 + Decimal(match[2])) * UNITS["in"]
            return f"{quantity.normalize():f} cm"
        if match := MEASURE.fullmatch(text):
            unit = match[2].casefold()
            length = unit in {"cm", "m", "in"}
            if length == (field in LENGTH_FIELDS):
                quantity = Decimal(match[1]) * UNITS[unit]
                base = "cm" if length else "kg"
                return f"{quantity.normalize():f} {base}"
    return text if field == "description" else text.casefold()


def field_values(field, value):
    if field in MULTI_VALUE_FIELDS:
        return value if isinstance(value, list) else [value]
    return [value]


def mapped_property(section, field, comparable):
    if section == "personal_details" and field in {"Born", "Died"} and isinstance(comparable, str):
        if ISO_DATE.fullmatch(comparable):
            return "facts", "birthDate" if field == "Born" else "deathDate"
    return section, field
