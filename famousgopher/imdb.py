"""Collect the IMDb person selected in the search tab and their published biography."""
import json
import re
from datetime import UTC, datetime
from html import unescape
from urllib.parse import parse_qs, urlencode, urlsplit

PERSON = re.compile(r"https://www\.imdb\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?name/(nm\d+)/?(?:[?#].*)?$")
PROFILE_ROWS = """
    rows => rows.flatMap(row => {
        const label = row.firstElementChild.innerText.trim();
        if (!['Alternative names', 'Nickname', 'Nicknames', 'Official sites', 'Social media',
              'Birth name', 'Height', 'Born', 'Died'].includes(label)) return [];
        const content = row.querySelector(':scope > div');
        const items = content.querySelectorAll(':scope > ul > li, :scope > ul > [data-testid]');
        const values = items.length
            ? Array.from(items, item => item.innerText.trim()).filter(Boolean)
            : [content.innerText.trim()].filter(Boolean);
        const links = Array.from(content.querySelectorAll('a[href]'), anchor => ({
            label: anchor.innerText.trim(), url: anchor.href
        }));
        return values.length ? [{label, values, links}] : [];
    })
"""


def search_url(name):
    return "https://www.imdb.com/find/?" + urlencode({"q": name, "s": "nm"})


def read_person(page):
    imdb_id = PERSON.fullmatch(page.url)[1]
    url = f"https://www.imdb.com/name/{imdb_id}/"
    main = page.locator("main")
    main.locator("h1").wait_for()
    script = page.locator('script[type="application/ld+json"]').first
    data = json.loads(script.text_content())["mainEntity"]
    facts = {key: data[key] for key in ("birthDate", "deathDate", "jobTitle") if data.get(key)}
    performer = {}
    suffix = main.get_by_test_id("hero__primary-text-suffix").all_text_contents()
    if suffix and suffix[0].strip():
        performer["disambiguation"] = suffix[0].strip()

    personal_section = main.get_by_test_id("PersonalDetails")
    for label in ("Alternative names", "Official sites", "Social media"):
        control = personal_section.get_by_role("button", name=f"Expand {label}", exact=True)
        if control.count():
            control.press("Enter")
    personal_rows = personal_section.locator('li[data-testid^="nm_pd_"]').evaluate_all(PROFILE_ROWS)
    bio_url = url + "bio/"
    page.goto(bio_url, wait_until="domcontentloaded")
    main.get_by_role("heading", name="Biography", exact=True).first.wait_for()
    overview_rows = main.get_by_test_id("sub-section-overview").locator(
        'li[data-testid="list-item"]'
    ).evaluate_all(PROFILE_ROWS)
    biographies = [text.strip() for text in main.get_by_test_id("sub-section-mini_bio")
                   .locator(".ipc-html-content-inner-div").all_inner_texts() if text.strip()]
    statements = []
    biographies = list(dict.fromkeys(biographies))
    summaries = [(bio_url, text) for text in biographies]
    if data.get("description"):
        summaries.append((url, unescape(data["description"])))
    if summaries:
        facts["description"] = summaries[0][1]
        statements.extend({"section": "facts", "field": "description", "value": text,
                           "statement": {"url": source_url, "text": text}} for source_url, text in summaries)

    aliases = []
    sites = {}
    personal = {}
    for rows, source_url in ((personal_rows, url), (overview_rows, bio_url)):
        for row in rows:
            label, values = row["label"], row["values"]
            if label in {"Alternative names", "Nickname", "Nicknames"}:
                aliases.extend(name.strip() for value in values for name in value.splitlines() if name.strip())
            elif label in {"Official sites", "Social media"}:
                for link in row["links"]:
                    parts = urlsplit(link["url"])
                    if parts.scheme in {"http", "https"} and not (
                        parts.hostname == "imdb.com" or parts.hostname.endswith(".imdb.com")
                    ):
                        sites.setdefault(link["url"], link)
            elif label == "Birth name":
                personal[label] = values[0]
                statements.append({"section": "personal_details", "field": label, "value": values[0],
                                   "statement": {"url": source_url, "text": values[0]}})
            elif label == "Height":
                performer["height_cm"] = values[0]
                statements.append({"section": "performer", "field": "height_cm", "value": values[0],
                                   "statement": {"url": source_url, "text": values[0]}})
            elif label in {"Born", "Died"}:
                date_label, place_label, place_query = {
                    "Born": ("birthDate", "Birthplace", "birth_place"),
                    "Died": ("deathDate", "Place of death", "death_place"),
                }[label]
                place_links = [link["label"] for link in row["links"]
                               if place_query in parse_qs(urlsplit(link["url"]).query)]
                parts = values if len(values) > 1 else values[0].split(" · ", 1)
                dates = [part for part in parts[:1] if part not in place_links]
                places = parts[1:] if dates else parts
                if dates:
                    facts.setdefault(date_label, dates[0])
                    statements.append({"section": "facts", "field": date_label, "value": dates[0],
                                       "statement": {"url": source_url, "text": values}})
                if places:
                    place = ", ".join(places)
                    personal[place_label] = place
                    statements.append({"section": "personal_details", "field": place_label, "value": place,
                                       "statement": {"url": source_url, "text": values}})
    if aliases:
        performer["alias_list"] = list(dict.fromkeys(aliases))
    for key in ("birthDate", "deathDate"):
        if data.get(key):
            statements.append({"section": "facts", "field": key, "value": data[key],
                               "statement": {"url": url, key: data[key]}})
    return {
        "id": imdb_id,
        "url": url,
        "name": data["name"],
        "scanned": datetime.now(UTC).isoformat(timespec="seconds"),
        "personal_details": personal,
        "facts": facts,
        "performer": performer,
        "source_statements": statements,
        "official_sites": list(sites.values()),
    }


def scan(page, name):
    page.goto(search_url(name), wait_until="domcontentloaded")
    match = page.wait_for_function(r"""({query, pattern}) => {
        const profile = new RegExp(pattern);
        if (profile.test(location.href)) return location.href;
        if (!location.pathname.endsWith('/find/')) return false;
        const normalize = text => text.normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase();
        const exact = new Map();
        for (const link of document.querySelectorAll('main a.ipc-title-link-wrapper[href]')) {
            if (!link.getClientRects().length || !profile.test(link.href) || normalize(link.innerText) !== normalize(query))
                continue;
            exact.set(new URL(link.href).pathname, link.href);
        }
        return exact.size === 1 && exact.values().next().value;
    }""", arg={"query": name, "pattern": PERSON.pattern}, timeout=180_000).json_value()
    if not PERSON.fullmatch(page.url):
        page.goto(match, wait_until="domcontentloaded")
    page.wait_for_url(PERSON, wait_until="domcontentloaded", timeout=180_000)
    return read_person(page)
