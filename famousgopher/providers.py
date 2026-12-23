"""Person directories using the active Chrome profile."""
import json
import re
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlencode, urlsplit

from PySide6.QtCore import QLocale

from . import imdb
from .evidence import normalized

BIRTHDAYS = "www.famousbirthdays.com"
BABEPEDIA = "www.babepedia.com"
MODELS = "models.com"
BODYSIZEX = "bodysizex.com"
CELEBRITY_INSIDE = "celebrityinside.com"
FAMOUS_PEOPLE = "www.thefamouspeople.com"
FAMOUS_PEOPLE_PROFILE = re.compile(r"https://www\.thefamouspeople\.com/profiles/[^/?#]+-(\d+)\.php(?:[?#].*)?")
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


MEASUREMENT_FIELDS = {
    "height": ("performer", "height_cm"),
    "weight": ("performer", "weight"),
    "body measurements": ("performer", "measurements"),
    "race / ethnicity": ("performer", "ethnicity"),
    "race/ethnicity": ("performer", "ethnicity"),
    "eye color": ("performer", "eye_color"),
    "hair color": ("performer", "hair_color"),
    "skin color": ("performer", "skin_color"),
    "date of birth": ("facts", "birthDate"),
    "occupation": ("facts", "jobTitle"),
    "nicknames": ("performer", "alias_list"),
    "complete name": ("personal_details", "Full name"),
    "birth name": ("personal_details", "Birth name"),
    "birthplace": ("personal_details", "Birthplace"),
    "nationality": ("personal_details", "Nationality"),
    "bra size": ("personal_details", "Bra size"),
    "cup size": ("personal_details", "Cup size"),
    "breast/bust size": ("personal_details", "Bust"),
    "waist size": ("personal_details", "Waist"),
    "hips size": ("personal_details", "Hips"),
    "dress size": ("personal_details", "Dress size"),
    "shoe (feet) size": ("personal_details", "Shoe size"),
    "shoe size": ("personal_details", "Shoe size"),
    "build": ("personal_details", "Build"),
    "chest size": ("personal_details", "Chest"),
    "biceps": ("personal_details", "Biceps"),
    "penis length": ("performer", "penis_length"),
}
MEASUREMENT_PLACEHOLDERS = UNPUBLISHED | {"–", "—"}
METRIC_MEASUREMENT = re.compile(r"\b\d+(?:\.\d+)?\s*(?:cm|kg)\b", re.IGNORECASE)
BODY_HEIGHT = re.compile(r"\b\d+\s+feet\s+\d+(?:\.\d+|[¼½¾])?\s+inches?\b", re.IGNORECASE)
BODY_WEIGHT = re.compile(r"\b\d+(?:\.\d+)?\s+(?:kilograms?|pounds?)\b", re.IGNORECASE)
SHOE_SIZE = re.compile(r"(?:US (\d+(?:\.\d+)?)|(\d+(?:\.\d+)?) \(US\))", re.IGNORECASE)


def measurement_search(page, host, name, results):
    page.goto(f"https://{host}/?{urlencode({'s': name})}", wait_until="domcontentloaded")
    urls = set(page.locator(results).evaluate_all("links => links.map(link => link.href)"))
    page.wait_for_url(lambda url: url in urls, wait_until="domcontentloaded", timeout=WAIT)


def measurement_profile(url, source_id, name, rows):
    targets = {"personal_details": {}, "performer": {}, "facts": {}}
    statements = []
    for source_section, label, value, original in rows:
        key = label.casefold()
        if key not in MEASUREMENT_FIELDS or value.casefold() in MEASUREMENT_PLACEHOLDERS:
            continue
        section, field = MEASUREMENT_FIELDS[key]
        if field in {"height_cm", "weight", "penis_length", "Bust", "Waist", "Hips", "Chest", "Biceps"} and (
            metric := METRIC_MEASUREMENT.search(value)
        ):
            value = metric[0]
        if field == "Shoe size" and (size := SHOE_SIZE.fullmatch(value)):
            value = f"{next(number for number in size.groups() if number)} US"
        if field == "birthDate":
            value = normalized(field, value)
        if field in {"jobTitle", "alias_list"}:
            value = [item.strip() for item in value.split(",") if item.strip()]
        targets[section].setdefault(field, value)
        statements.append({"section": section, "field": field, "value": value,
                           "statement": {"source_section": source_section, "text": original}})
    person = record(url, name, targets["personal_details"], targets["facts"], [])
    person.update(id=source_id, performer=targets["performer"], source_statements=statements)
    return person


def bodysizex(page, name):
    measurement_search(page, BODYSIZEX, name, "article h2.post-title a[href]")
    title = page.locator("h1.post-title").inner_text(timeout=WAIT).strip()
    article = page.locator("article.post")
    article_id = re.search(r"\bpost-(\d+)\b", article.get_attribute("class"))[1]
    rows = article.locator(".wp-block-heading, figure.wp-block-table tr").evaluate_all("""nodes => {
        let section;
        const rows = [];
        for (const node of nodes) {
            if (node.tagName !== 'TR') {
                section = node.innerText.trim();
                continue;
            }
            const [label, value] = Array.from(node.cells, cell => cell.innerText.trim());
            rows.push([section, label, value, {[label]: value}]);
        }
        return rows;
    }""")
    url = page.locator('link[rel="canonical"]').get_attribute("href")
    return measurement_profile(url, f"{BODYSIZEX}-{article_id}", title, rows)


def celebrity_inside(page, name):
    measurement_search(page, CELEBRITY_INSIDE, name, 'h2 a[href*="/body-measurements/"]')
    blocks = page.locator("article .entry > p, article .entry > ul").evaluate_all("""nodes => nodes
        .map(node => ({heading: node.matches('p') && node.querySelector('strong')?.innerText.trim(),
                       text: node.innerText.trim(),
                       items: Array.from(node.querySelectorAll(':scope > li'), item => item.innerText.trim())}))
    """)
    section = ""
    title = next(block["heading"].removesuffix(" Personal Details:") for block in blocks
                 if block["heading"] and block["heading"].endswith(" Personal Details:"))
    rows = []
    prose = []
    equivalents = {}
    for block in blocks:
        if block["heading"] and block["heading"].endswith(":"):
            section = block["heading"].removeprefix(f"{title} ").removesuffix(":")
            continue
        if section not in {"Summary", "Personal Details", "Body Measurements"}:
            continue
        fields = dict((label.strip(), value.strip()) for text in block["items"]
                      for label, separator, value in [text.partition(":")] if separator)
        for label, value in fields.items():
            rows.append((section, label, value, {label: value}))
        for field, labels in (("Height", ("Height in Centimeters", "Height in Feet")),
                              ("Weight", ("Weight in Kilograms", "Weight in Pounds"))):
            reports = {label: fields[label] for label in labels if label in fields}
            if reports:
                preferred = next(iter(reports.values()))
                rows.append((section, field, preferred, reports))
                for spelling in reports.values():
                    equivalents[section, field, spelling.casefold()] = preferred
        if section == "Body Measurements" and not block["items"]:
            if height := BODY_HEIGHT.search(block["text"]):
                prose.append((section, "Height", height[0], height[0]))
            if weight := BODY_WEIGHT.search(block["text"]):
                value = re.sub(r"\s+kilograms?$", " kg", weight[0], flags=re.IGNORECASE)
                prose.append((section, "Weight", value, weight[0]))
    for section, field, value, original in prose:
        rows.append((section, field, equivalents.get((section, field, value.casefold()), value), original))
    url = page.locator('link[rel="canonical"]').get_attribute("href")
    shortlink = page.locator('link[rel="shortlink"]').get_attribute("href")
    article_id, = parse_qs(urlsplit(shortlink).query)["p"]
    return measurement_profile(url, f"{CELEBRITY_INSIDE}-{article_id}", title, rows)


FAMOUS_PEOPLE_FIELDS = {
    "birthday": ("facts", "birthDate"),
    "died on": ("facts", "deathDate"),
    "born in": ("personal_details", "Birthplace"),
    "born country": ("personal_details", "Birth country"),
    "died in": ("personal_details", "Place of death"),
    "ancestry": ("personal_details", "Ancestry"),
    "nationality": ("personal_details", "Nationality"),
    "citizenship": ("personal_details", "Countries of citizenship"),
    "also known as": ("performer", "alias_list"),
    "gender": ("performer", "gender"),
    "birth name": ("personal_details", "Birth name"),
    "ethnicity": ("performer", "ethnicity"),
    "height": ("performer", "height_cm"),
    "weight": ("performer", "weight"),
    "measurements": ("performer", "measurements"),
    "occupation": ("facts", "jobTitle"),
    "occupations": ("facts", "jobTitle"),
    "hair color": ("performer", "hair_color"),
    "eye color": ("performer", "eye_color"),
    "skin color": ("performer", "skin_color"),
    "tattoos": ("performer", "tattoos"),
    "piercings": ("performer", "piercings"),
}
FAMOUS_PEOPLE_CITIZENSHIP = re.compile(r"\b(?:has|holds) (?:dual )?citizenship\s*[-–—:]\s*([^.]+)\.",
                                       re.IGNORECASE)


def famous_people(page, name):
    search_form(page, FAMOUS_PEOPLE, '#cse-search-box input[name="q"]', name)
    page.wait_for_url(FAMOUS_PEOPLE_PROFILE, wait_until="domcontentloaded", timeout=WAIT)
    url = page.locator('meta[property="og:url"]').get_attribute("content")
    source_id = FAMOUS_PEOPLE_PROFILE.fullmatch(url)[1]
    title = page.locator(".pname h1").evaluate("""node => {
        const copy = node.cloneNode(true);
        copy.querySelector('.bio')?.remove();
        return copy.textContent.trim();
    }""")
    rows = page.locator(".main_qf .quickfactsdata, .fps-desc > .quickfactsdata").evaluate_all("""nodes =>
        nodes.flatMap(node => {
            const label = node.querySelector('.quickfactstitle')?.textContent.trim();
            if (!label) return [];
            return [[node.closest('.main_qf') ? 'Profile' : 'Quick Facts',
                     label.replace(/:$/, ''), node.innerText.trim().slice(label.length).trim()]];
        })
    """)
    biography = page.locator(".sec_heading, .newpara_desc").evaluate_all("""nodes => {
        const sections = {};
        let heading;
        for (const node of nodes) {
            if (node.matches('.sec_heading')) {
                heading = node.innerText.trim();
            } else if (heading && node.innerText.trim()) {
                (sections[heading] ??= []).push(node.innerText.trim());
            }
        }
        return sections;
    }""")
    targets = {"personal_details": {}, "performer": {}, "facts": {}}
    statements = []

    def observe(source_section, label, original, section, field, value):
        targets[section].setdefault(field, value)
        statements.append({"section": section, "field": field, "value": value,
                           "statement": {"source_section": source_section, "text": {label: original}}})

    for source_section, label, original in rows:
        key = label.casefold()
        if original.casefold() in MEASUREMENT_PLACEHOLDERS:
            continue
        if key == "years active" and (span := CAREER_SPAN.match(original)):
            observe(source_section, label, original, "performer", "career_start", span[1])
            observe(source_section, label, original, "performer", "career_end", span[2])
        if key not in FAMOUS_PEOPLE_FIELDS:
            continue
        section, field = FAMOUS_PEOPLE_FIELDS[key]
        value = original
        if field in {"birthDate", "deathDate"}:
            value = normalized(field, original.split(" (", 1)[0])
        elif field in {"height_cm", "weight"}:
            measurement = re.search(r"\b\d+(?:\.\d+)?\s*(?:cm|m|kg)\b", original, re.IGNORECASE)
            value = measurement[0] if measurement else original.split(", ", 1)[0]
        elif field in {"alias_list", "jobTitle", "Countries of citizenship"}:
            value = [item.strip() for item in re.split(r",| and ", original) if item.strip()]
        observe(source_section, label, original, section, field, value)

    occupations = page.locator(".fps-desc > p .combi_links a.also_listed_bottom").all_inner_texts()
    occupations = [label.strip() for label in occupations if not re.search(
        r"\b(?:men|women|males|females|people|celebrities|personalities)$", label.strip(), re.IGNORECASE)]
    if occupations:
        singular = {"Actresses": "Actress", "Actors": "Actor", "Directors": "Director"}
        jobs = [singular.get(label, label) for label in occupations]
        observe("Quick Facts", "Occupation categories", occupations, "facts", "jobTitle", jobs)

    for heading, display in (("Childhood & Early Life", "Childhood and early life"), ("Career", "Career"),
                             ("Major Works", "Major works")):
        if heading in biography:
            text = "\n\n".join(biography[heading])
            observe(heading, heading, text, "personal_details", display, text)
    for heading, paragraphs in biography.items():
        if not heading.startswith("Personal Life"):
            continue
        for paragraph in paragraphs:
            if match := FAMOUS_PEOPLE_CITIZENSHIP.search(paragraph):
                countries = [country.strip() for country in re.split(r",| and ", match[1]) if country.strip()]
                observe(heading, "Citizenship", match[0], "personal_details", "Countries of citizenship", countries)

    person = record(url, title, targets["personal_details"], targets["facts"], [])
    person.update(id=source_id, performer=targets["performer"], source_statements=statements)
    return person


PROVIDERS = {
    "www.imdb.com": imdb.scan,
    BIRTHDAYS: famous_birthdays,
    BABEPEDIA: babepedia,
    MODELS: models,
    BODYSIZEX: bodysizex,
    CELEBRITY_INSIDE: celebrity_inside,
    FAMOUS_PEOPLE: famous_people,
}
