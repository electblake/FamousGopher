"""Person directories using the active Chrome profile."""
import json
import re
from datetime import UTC, datetime
from urllib.parse import urlsplit

from PySide6.QtCore import QLocale

from . import imdb

BIRTHDAYS = "www.famousbirthdays.com"
BABEPEDIA = "www.babepedia.com"
MODELS = "models.com"
WAIT = 180_000
UNPUBLISHED = {"", "-", "n/a", "unknown", "not specified"}
AUGMENTATION = {"real/natural": False, "fake/enhanced": True}
CAREER_SPAN = re.compile(r"^(\d{4})\s*[-–]\s*(\d{4}|present)\b", re.IGNORECASE)
BABEPEDIA_DATE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th) of ([A-Za-z]+) (\d{4})\b")


def record(profile_url, name, details, facts, links):
    url = urlsplit(profile_url)
    host = url.hostname.removeprefix("www.")
    slug = url.path.rstrip("/").removesuffix("/bio").split("/")[-1].removesuffix(".html")
    return {
        "id": f"{host}-{slug}",
        "url": url._replace(query="", fragment="").geturl(),
        "name": name,
        "scanned": datetime.now(UTC).isoformat(timespec="seconds"),
        "personal_details": details,
        "facts": facts,
        "official_sites": [
            {"label": urlsplit(link).hostname, "url": link}
            for link in dict.fromkeys(links)
            if urlsplit(link).scheme in {"http", "https"}
            and urlsplit(link).hostname.removeprefix("www.") != host
        ],
    }


def search_form(page, host, selector, name):
    page.goto(f"https://{host}/", wait_until="domcontentloaded")
    search = page.locator(selector)
    search.fill(name, timeout=WAIT)
    search.press("Enter")


def famous_birthdays(page, name):
    search_form(page, BIRTHDAYS, "#main-search", name)
    page.wait_for_url(re.compile(r"https://www\.famousbirthdays\.com/people/[^/]+\.html"),
                      wait_until="domcontentloaded", timeout=WAIT)
    return read_famous_birthdays(page)


def read_famous_birthdays(page):
    script = page.locator('script[type="application/ld+json"]').first
    graph = json.loads(script.text_content())["@graph"]
    person = next(node for node in graph if node["@type"] == "Person")
    details = {}
    if "birthPlace" in person:
        details["Birthplace"] = person["birthPlace"]["name"]
        territories = {
            QLocale.territoryToString(locale.territory()).casefold()
            for locale in QLocale.matchingLocales(QLocale.AnyLanguage, QLocale.AnyScript, QLocale.AnyTerritory)
        }
        birthplace = page.locator("p").filter(has=page.get_by_text("Birthplace", exact=True))
        for label in birthplace.locator('a[href^="/birthplace/"]').all_inner_texts():
            if label.strip().casefold() in territories:
                details["Birth country"] = label.strip()
    facts = {key: person[key] for key in ("birthDate", "deathDate", "jobTitle", "description")
             if key in person}
    for label in ("About", "Before fame", "Trivia", "Family life", "Associated with"):
        heading = page.get_by_role("heading", name=label, exact=True)
        paragraphs = heading.locator("xpath=following-sibling::*[1][self::p]").all_inner_texts()
        biography = "\n".join(paragraph.strip() for paragraph in paragraphs if paragraph.strip())
        if label == "About":
            if biography and not facts.get("description"):
                facts["description"] = biography
        elif biography and biography != facts.get("description"):
            details[label] = biography
    links = [link for field, urls in person.items() if field == "sameAs" for link in urls
             if urlsplit(link).hostname.removeprefix("www.") in {
                 "instagram.com", "tiktok.com", "youtube.com", "x.com", "twitter.com",
                 "facebook.com", "twitch.tv"}]
    return record(person["url"], person["name"], details, facts, links)


def babepedia(page, name):
    search_form(page, BABEPEDIA, 'input[placeholder*="search" i]:visible', name)
    page.wait_for_url(re.compile(r"https://www\.babepedia\.com/babe/[^/?#]+"),
                      wait_until="domcontentloaded", timeout=WAIT)
    return read_babepedia(page)


def field_report(section, field, value, raw):
    return {"section": section, "field": field, "value": value, "statement": {"text": raw}}


def read_babepedia(page):
    title = page.locator("h1#babename").inner_text(timeout=WAIT).strip()
    rows = page.locator(".info-item > .label + .value").evaluate_all("""values => values.map(value => {
        const label = value.previousElementSibling.innerText.trim().replace(/:$/, "");
        const content = value.cloneNode(true);
        content.querySelectorAll('.countryrank, small, #cupconversions').forEach(node => node.remove());
        return [label, content.textContent.trim()];
    })""")
    fields = {label: value for label, value in rows if value.casefold() not in UNPUBLISHED}
    details = {key: fields[key] for key in ("Birthplace", "Nationality", "Bra/cup size") if key in fields}
    if "Nationality" in details:
        details["Nationality"] = details["Nationality"].removeprefix("(").removesuffix(")")
    professions = [job.strip() for label in ("Profession", "Professions") if label in fields
                   for job in fields[label].split(",") if job.strip()]
    facts = {"jobTitle": list(dict.fromkeys(professions))} if professions else {}
    performer = {key: fields[label] for label, key in {
        "Ethnicity": "ethnicity", "Hair color": "hair_color", "Eye color": "eye_color", "Skin color": "skin_color",
        "Height": "height_cm", "Weight": "weight", "Measurements": "measurements",
        "Tattoos": "tattoos", "Piercings": "piercings",
    }.items() if label in fields}
    aliases = page.locator("#aliasinfo .aliasname").all_text_contents()
    headings = page.locator("#aka").evaluate_all("""rows => rows.map(row => {
        const heading = row.cloneNode(true);
        heading.querySelectorAll('small').forEach(node => node.remove());
        return heading.textContent.trim();
    })""")
    aliases.extend(alias for heading in headings for alias in heading.split(" - "))
    aliases = list(dict.fromkeys(alias.strip() for alias in aliases if alias.strip()))
    if aliases:
        performer["alias_list"] = aliases
    statements = []
    for label, field in (("Born", "birthDate"), ("Died", "deathDate")):
        if label in fields:
            raw = fields[label]
            match = BABEPEDIA_DATE.search(raw)
            value = datetime.strptime(" ".join(match.groups()), "%d %B %Y").date().isoformat() if match else raw
            facts[field] = value
            statements.append(field_report("facts", field, value, raw))
    if "Years active" in fields:
        years = fields["Years active"]
        if span := CAREER_SPAN.match(years):
            for key, value in (("career_start", span[1]), ("career_end", span[2])):
                performer[key] = value
                statements.append(field_report("performer", key, value, years))
        else:
            details["Years active"] = years
    if "Boobs" in fields and (key := fields["Boobs"].casefold()) in AUGMENTATION:
        performer["fake_tits"] = AUGMENTATION[key]
        statements.append(field_report("performer", "fake_tits", performer["fake_tits"], fields["Boobs"]))
    links = page.locator("#socialicons > a[href]").evaluate_all("as => as.map(a => a.href)")
    imdb_links = [match[1] for link in links if (match := imdb.PERSON.fullmatch(link))]
    person = record(page.url, title, details, facts, [link for link in links if not imdb.PERSON.fullmatch(link)])
    person["performer"] = performer
    person["source_statements"] = statements
    if imdb_links:
        person["external_ids"] = {"imdb.com": imdb_links[0]}
    return person


def models(page, name):
    page.goto(f"https://{MODELS}/", wait_until="domcontentloaded")
    page.locator('input[name="keywords"]:visible').fill(name, timeout=WAIT)
    page.wait_for_url(re.compile(r"https://models\.com/models/[^/?#]+/?(?:[?#].*)?$"),
                      wait_until="domcontentloaded", timeout=WAIT)
    return read_models(page)


def read_models(page):
    name = page.locator("#nameBox h3").inner_text().strip()
    url = page.locator('meta[property="og:url"]').get_attribute("content")
    details = {}
    performer = {}
    facts = {}
    statements = []
    for detail in page.locator("#biodata > div").all_inner_texts():
        label, separator, value = detail.strip().partition(":")
        if separator and label == "Nationality" and value.strip():
            details[label] = value.strip()

    roles = page.locator("#bio > h5").all_inner_texts()
    if roles:
        facts["jobTitle"] = list(dict.fromkeys(role.strip() for role in roles if role.strip()))
    biographies = page.locator("#biotxt > .mdcdbmore").all_text_contents()
    if biographies:
        facts["description"] = "\n\n".join(text.strip() for text in biographies if text.strip())

    agencies = page.locator("#p-credits li").evaluate_all("""rows => rows.flatMap(row => {
        const agency = row.querySelector('a[href^="/agency/"], a[href^="https://models.com/agency/"]');
        if (!agency) return [];
        const location = Array.from(row.childNodes)
            .filter(node => node.nodeType === Node.TEXT_NODE)
            .map(node => node.textContent.trim()).filter(Boolean).join(' ');
        return [{name: agency.textContent.trim(), location}];
    })""")
    if agencies:
        details["Agencies"] = list(dict.fromkeys(agency["name"] for agency in agencies))
        statements.extend(field_report("personal_details", "Agencies", agency["name"], agency)
                          for agency in agencies)

    observations = {}
    tables = page.locator("#cmtable, #inchtable").evaluate_all("""tables => tables.map(table => ({
        metric: table.id === 'cmtable',
        headers: Array.from(table.querySelectorAll('thead th'), cell => cell.textContent.trim()),
        values: Array.from(table.querySelectorAll('tbody tr:first-child td'), cell => cell.textContent.trim())
    }))""")
    for table in sorted(tables, key=lambda table: not table["metric"]):
        for label, raw in zip(table["headers"], table["values"], strict=True):
            if raw.casefold() in UNPUBLISHED:
                continue
            field, _, unit = label.partition(" (")
            observations.setdefault(field, []).append({"label": label, "unit": unit.removesuffix(")"), "value": raw})

    for field, (section, key) in {
        "Hair": ("performer", "hair_color"), "Eyes": ("performer", "eye_color"),
        "Height": ("performer", "height_cm"), "Bust": ("personal_details", "Bust"),
        "Waist": ("personal_details", "Waist"), "Hips": ("personal_details", "Hips"),
        "Shoe": ("personal_details", "Shoe size"),
    }.items():
        if field not in observations:
            continue
        reports = observations[field]
        unit, value = reports[0]["unit"], reports[0]["value"]
        if field == "Shoe" and unit:
            value = f"{value} {unit.upper()}"
        elif unit == "cm" or unit == "in" and not value.endswith(('"', "″")):
            value = f"{value} {unit}"
        target = performer if section == "performer" else details
        target[key] = value
        statements.append(field_report(section, key, value, reports))

    links = page.locator("#socialLinks a[href]").evaluate_all("as => as.map(a => a.href)")
    person = record(url, name, details, facts, links)
    person["performer"] = performer
    person["source_statements"] = statements
    return person


PROVIDERS = {
    "www.imdb.com": imdb.scan,
    BIRTHDAYS: famous_birthdays,
    BABEPEDIA: babepedia,
    MODELS: models,
}
