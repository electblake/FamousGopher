"""Collect one person selected in the IMDb search tab."""
import json
import re
from datetime import UTC, datetime
from urllib.parse import urlencode, urlsplit

PERSON = re.compile(r"https://www\.imdb\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?name/(nm\d+)/(?:\?.*)?$")


def search_url(name):
    return "https://www.imdb.com/find/?" + urlencode({"q": name, "s": "nm"})


def read_person(page):
    script = page.locator('script[type="application/ld+json"]').first
    data = json.loads(script.text_content(timeout=180_000))
    imdb_id = PERSON.fullmatch(page.url)[1]
    page.locator("main").wait_for()
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    heading = page.get_by_text("Personal details", exact=True).first
    heading.scroll_into_view_if_needed()
    details = heading.locator("xpath=ancestor::section[1]")
    personal = details.locator("li").evaluate_all("""rows => {
        const fields = {};
        for (const row of rows) {
            const [label, ...values] = row.innerText.split("\\n");
            if (["Height", "Born", "Died", "Birth name", "Alternative names"].includes(label)) {
                fields[label] = values.join(", ");
            }
        }
        return fields;
    }""")
    sites = page.get_by_text("Official sites", exact=True).locator(
        "xpath=ancestor::li[1]//a[@href]"
    ).evaluate_all("""anchors => anchors.map(a => ({label: a.innerText, url: a.href}))""")
    return {
        "id": imdb_id,
        "url": f"https://www.imdb.com/name/{imdb_id}/",
        "name": data["name"],
        "scanned": datetime.now(UTC).isoformat(timespec="seconds"),
        "personal_details": personal,
        "facts": {key: data[key] for key in (
            "birthDate", "deathDate", "jobTitle", "description"
        ) if key in data},
        "official_sites": [site for site in sites
                           if urlsplit(site["url"]).scheme in {"http", "https"}
                           and urlsplit(site["url"]).hostname != "www.imdb.com"],
    }


def scan(page, name):
    page.goto(search_url(name), wait_until="domcontentloaded")
    page.wait_for_url(PERSON, wait_until="domcontentloaded", timeout=180_000)
    return read_person(page)
