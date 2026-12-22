"""Person directories using the active Chrome profile."""
import json
import re
from datetime import UTC, datetime
from urllib.parse import urlencode, urlsplit

from PySide6.QtCore import QLocale

from . import imdb

BIRTHDAYS = "www.famousbirthdays.com"
BABEPEDIA = "www.babepedia.com"
FREEONES = "www.freeones.com"
WAIT = 180_000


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
    title = page.locator("h1#babename").inner_text(timeout=WAIT).strip()
    fields = page.locator("span:has(+ span)").evaluate_all("""labels => {
        const fields = {};
        for (const label of labels) {
            const key = label.innerText.trim().replace(/:$/, "");
            if (["Born", "Died", "Birthplace", "Nationality", "Profession", "Years active",
                 "Height", "Hair color", "Eye color"].includes(key)) {
                fields[key] = label.nextElementSibling.innerText.trim();
            }
        }
        return fields;
    }""")
    links = page.locator("#socialicons > a[href]").evaluate_all("as => as.map(a => a.href)")
    return record(page.url, title, fields, {}, links)


def freeones(page, name):
    page.goto(f"https://{FREEONES}/?{urlencode({'s': name})}", wait_until="domcontentloaded")
    page.locator("h1.performer-title").wait_for(timeout=WAIT)
    slug = urlsplit(page.url).path.split("/")[1]
    page.goto(f"https://{FREEONES}/{slug}/bio/", wait_until="domcontentloaded")
    rows = page.locator("div[data-fxgp-bio-field-container][data-field-value]")
    page.locator('div[data-field-key="name"][data-field-value]').wait_for(
        state="attached", timeout=WAIT)
    data = rows.evaluate_all("""rows => Object.fromEntries(rows
        .filter(row => row.dataset.fieldValue !== "N/A")
        .map(row => [row.dataset.fieldKey, row.dataset.fieldValue]))""")
    labels = {"dateOfBirth": "Born", "country": "Country", "height": "Height",
              "careerStart": "Career start", "careerStatus": "Career status",
              "hairColor": "Hair color", "eyeColor": "Eye color"}
    details = {label: data[key] for key, label in labels.items() if key in data}
    links = page.locator("div.follow a[href]").evaluate_all("as => as.map(a => a.href)")
    return record(page.url, data["name"], details, {}, links)


PROVIDERS = {
    "www.imdb.com": imdb.scan,
    BIRTHDAYS: famous_birthdays,
    BABEPEDIA: babepedia,
    FREEONES: freeones,
}
