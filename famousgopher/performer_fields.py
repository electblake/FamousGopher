"""Shared performer fields and user-facing property labels."""
PERFORMER_FIELDS = {
    "alias_list": "Aliases",
    "disambiguation": "Disambiguation",
    "gender": "Gender",
    "ethnicity": "Ethnicity",
    "country": "Country",
    "birthdate": "Birth date",
    "death_date": "Death date",
    "hair_color": "Hair color",
    "eye_color": "Eye color",
    "skin_color": "Skin color",
    "tattoos": "Tattoos",
    "piercings": "Piercings",
    "height_cm": "Height",
    "weight": "Weight",
    "measurements": "Measurements",
    "fake_tits": "Breast augmentation",
    "penis_length": "Penis length",
    "circumcised": "Circumcision",
    "career_start": "Career start",
    "career_end": "Career end",
}

MEASUREMENT_UNITS = {"height_cm": "cm", "weight": "kg", "penis_length": "cm"}


def performer_value(field, value):
    if type(value) in (int, float) and field in MEASUREMENT_UNITS:
        return f"{value} {MEASUREMENT_UNITS[field]}"
    return value
