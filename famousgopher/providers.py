"""Person directories using the active Chrome profile."""
import json
import re
from datetime import UTC, datetime
from urllib.parse import urlencode, urlsplit

from . import imdb

BIRTHDAYS = "www.famousbirthdays.com"
BABEPEDIA = "www.babepedia.com"
FREEONES = "www.freeones.com"
WAIT = 180_000


def record(page, name, details, facts, links):
    url = urlsplit(page.url)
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
    script = page.locator('script[type="application/ld+json"]').first
    graph = json.loads(script.text_content())["@graph"]
    person = next(node for node in graph if node["@type"] == "Person")
    details = {}
    if "birthPlace" in person:
        details["Birthplace"] = person["birthPlace"]["name"]
    facts = {key: person[key] for key in ("birthDate", "deathDate", "jobTitle", "description")
             if key in person}
    links = [link for field, urls in person.items() if field == "sameAs" for link in urls
             if urlsplit(link).hostname.removeprefix("www.") in {
                 "instagram.com", "tiktok.com", "youtube.com", "x.com", "twitter.com",
                 "facebook.com", "twitch.tv"}]
    return record(page, person["name"], details, facts, links)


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
    return record(page, title, fields, {}, links)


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
    return record(page, data["name"], details, {}, links)


PROVIDERS = {
    "www.imdb.com": imdb.scan,
    BIRTHDAYS: famous_birthdays,
    BABEPEDIA: babepedia,
    FREEONES: freeones,
}
