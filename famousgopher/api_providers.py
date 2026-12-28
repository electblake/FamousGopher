"""Person search and collection through provider APIs."""
import json
from datetime import UTC, datetime
from itertools import batched
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

WIKIPEDIA = "en.wikipedia.org"
WIKIDATA = "www.wikidata.org"
TMDB = "www.themoviedb.org"
AGENT = "FamousGopher (https://github.com/electblake/FamousGopher)"
CLAIMS = {
    "P569": ("facts", "birthDate", "time"),
    "P570": ("facts", "deathDate", "time"),
    "P19": ("personal_details", "Birthplace", "item"),
    "P27": ("personal_details", "Countries of citizenship", "items"),
    "P106": ("facts", "jobTitle", "items"),
    "P21": ("performer", "gender", "item"),
    "P172": ("performer", "ethnicity", "item"),
    "P1884": ("performer", "hair_color", "item"),
    "P1340": ("performer", "eye_color", "item"),
    "P2048": ("performer", "height_cm", "quantity"),
    "P2067": ("performer", "weight", "quantity"),
    "P2031": ("performer", "career_start", "time"),
    "P2032": ("performer", "career_end", "time"),
    "P856": ("official_sites", None, "urls"),
    "P345": ("source_identifiers", "imdb.com", "string"),
}
WIKI_PERFORMER = {
    "other names": "alias_list", "gender": "gender", "ethnicity": "ethnicity", "country": "country",
    "hair color": "hair_color", "hair colour": "hair_color", "eye color": "eye_color",
    "eye colour": "eye_color", "skin color": "skin_color", "skin colour": "skin_color",
    "tattoos": "tattoos", "piercings": "piercings", "weight": "weight", "measurements": "measurements",
    "breast augmentation": "fake_tits", "penis length": "penis_length", "circumcision": "circumcised",
    "career start": "career_start", "career end": "career_end",
}


def mediawiki(host, **params):
    query = urlencode({"format": "json", "formatversion": 2, **params})
    request = Request(f"https://{host}/w/api.php?{query}", headers={"User-Agent": AGENT})
    with urlopen(request, timeout=25) as response:
        return json.load(response)


def profile(source_id, url, name, *, details, facts, links, performer=None, identifiers=None, statements=()):
    return {
        "id": str(source_id), "url": url, "name": name,
        "scanned": datetime.now(UTC).isoformat(timespec="seconds"),
        "personal_details": details, "facts": facts, "performer": performer or {},
        "external_ids": identifiers or {}, "source_statements": list(statements),
        "official_sites": [{"label": "", "url": link} for link in dict.fromkeys(links)
                           if link.startswith(("http://", "https://"))],
    }


def wikipedia_find(name):
    result = mediawiki(WIKIPEDIA, action="query", generator="search", gsrsearch=name, gsrlimit=15,
                       prop="pageprops", ppprop="wikibase_item")
    pages = sorted(result.get("query", {}).get("pages", []), key=lambda page: page["index"])
    identified = [(page, page["pageprops"]["wikibase_item"]) for page in pages if "pageprops" in page]
    people = wikidata_entities([qid for _, qid in identified], "claims|descriptions")
    return [(str(page["pageid"]), page["title"], people[qid]["descriptions"].get("en", {}).get("value", ""))
            for page, qid in identified if human(people[qid])]


def article_fields(page):
    return page.locator(".infobox tr").evaluate_all(r"""(rows, extra) => {
        const accepted = new Set(["born", "died", "birth name", "other names", "nationality",
            "citizenship", "occupation", "occupations", "years active", "height", "website", "birthplace", ...extra]);
        const fields = {};
        for (const row of rows) {
            const heading = row.querySelector(":scope > th");
            const data = row.querySelector(":scope > td");
            if (!heading || !data) continue;
            const key = heading.innerText.replace(/\s+/g, " ").trim().toLowerCase();
            if (!accepted.has(key)) continue;
            const value = data.cloneNode(true);
            value.querySelectorAll("sup, .noprint").forEach(node => node.remove());
            if (key === "website") {
                fields[key] = Array.from(data.querySelectorAll("a[href^='http']")).map(link => link.href);
            } else if (key === "born" || key === "died") {
                const date = value.querySelector(".bday, time[datetime]");
                const place = value.querySelector(".birthplace, .deathplace");
                fields[key] = {date: date?.getAttribute("datetime") || date?.textContent.trim(),
                    place: place?.textContent.trim(), text: value.textContent.trim()};
            } else if (key === "occupation" || key === "occupations" || key === "other names") {
                value.querySelectorAll("br").forEach(node => node.replaceWith("\n"));
                const entries = Array.from(value.querySelectorAll("li")).map(node => node.textContent.trim());
                fields[key] = entries.length ? entries : value.textContent.trim().split(/\n\s*/).filter(Boolean);
            } else {
                fields[key] = value.textContent.replace(/\\s+/g, " ").trim();
            }
        }
        return fields;
    }""", list(WIKI_PERFORMER))


def wikipedia_read(person_id, page):
    data, = mediawiki(WIKIPEDIA, action="query", pageids=person_id, prop="info|extracts",
                     inprop="url", exintro=1, explaintext=1)["query"]["pages"]
    page.goto(data["fullurl"], wait_until="domcontentloaded")
    page.locator("main").wait_for()
    fields = article_fields(page)
    facts = {"description": data["extract"].strip()} if data.get("extract") else {}
    details = {label: fields[key] for key, label in {
        "birth name": "Birth name", "nationality": "Nationality", "citizenship": "Citizenship",
        "years active": "Years active", "height": "Height", "birthplace": "Birthplace",
    }.items() if fields.get(key)}
    for key, date_key, place_key in (("born", "birthDate", "Birthplace"), ("died", "deathDate", "Place of death")):
        if key in fields:
            entry = fields[key]
            if entry.get("date"):
                facts[date_key] = entry["date"]
            if entry.get("place"):
                details[place_key] = entry["place"]
            elif entry["text"]:
                details[key.title()] = entry["text"]
    professions = fields.get("occupation") or fields.get("occupations")
    if professions:
        facts["jobTitle"] = professions
    performer = {target: fields[key] for key, target in WIKI_PERFORMER.items() if fields.get(key)}
    return profile(data["pageid"], data["fullurl"], data["title"], details=details, facts=facts,
                   links=fields.get("website", []), performer=performer)


def wikidata_entities(ids, props):
    entities = {}
    for group in batched(ids, 50):
        result = mediawiki(WIKIDATA, action="wbgetentities", ids="|".join(group),
                           props=props, languages="en", languagefallback=1)
        entities.update(result["entities"])
    return entities


def values(claims):
    return [(claim, claim["mainsnak"]["datavalue"]["value"]) for claim in claims
            if claim["rank"] != "deprecated" and claim["mainsnak"]["snaktype"] == "value"]


def human(entity):
    return any(value["id"] == "Q5" for _, value in values(entity["claims"].get("P31", [])))


def wikidata_find(name):
    records = mediawiki(WIKIDATA, action="wbsearchentities", search=name, language="en",
                        type="item", limit=25)["search"]
    entities = wikidata_entities([row["id"] for row in records], "claims")
    return [(row["id"], row["label"], row.get("description", "")) for row in records
            if human(entities[row["id"]])]


def structured_date(value):
    year, month, day = value["time"].split("T", 1)[0].lstrip("+").rsplit("-", 2)
    precision = value["precision"]
    if precision >= 11:
        return f"{year}-{month}-{day}"
    if precision == 10:
        return f"{year}-{month}"
    if precision == 9:
        return year
    return f"{year} (precision {precision})"


def wikidata_read(person_id):
    data = wikidata_entities([person_id], "claims|labels|aliases")[person_id]
    reports = {key: values(data["claims"].get(key, [])) for key in CLAIMS}
    ids = sorted({value["id"] for key, claims in reports.items()
                  if CLAIMS[key][2] in {"item", "items"} for _, value in claims}
                 | {value["unit"].rsplit("/", 1)[1] for key, claims in reports.items()
                    if CLAIMS[key][2] == "quantity" for _, value in claims if value["unit"] != "1"})
    entities = wikidata_entities(ids, "labels")
    labels = {key: entity["labels"]["en"]["value"] if "en" in entity["labels"] else key
              for key, entity in entities.items()}
    sections = {"facts": {}, "personal_details": {}, "performer": {}, "source_identifiers": {}}
    links = []
    statements = []
    for prop, (section, field, kind) in CLAIMS.items():
        published = []
        for statement, value in reports[prop]:
            if kind == "time":
                value = structured_date(value)
            elif kind in {"item", "items"}:
                value = labels[value["id"]]
            elif kind == "quantity":
                amount = value["amount"].lstrip("+")
                unit = value["unit"]
                if unit != "1":
                    unit_id = unit.rsplit("/", 1)[1]
                    unit = {"Q174728": "cm", "Q11573": "m", "Q11570": "kg"}.get(unit_id, labels[unit_id])
                    value = f"{amount} {unit}"
                else:
                    value = amount
            statements.append({"section": section, "field": field if field is not None else value,
                               "value": value, "statement": statement})
            published.append((statement["rank"] == "preferred", value))
        if published:
            if kind == "urls":
                links.extend(value for _, value in published)
            elif kind == "items":
                sections[section][field] = list(dict.fromkeys(value for _, value in published))
            else:
                sections[section][field] = max(published, key=lambda item: item[0])[1]
    aliases = [alias["value"] for alias in data["aliases"].get("en", [])]
    if aliases:
        sections["performer"]["alias_list"] = aliases
    return profile(person_id, f"https://{WIKIDATA}/wiki/{person_id}", data["labels"]["en"]["value"],
                   details=sections["personal_details"], facts=sections["facts"], links=links,
                   performer=sections["performer"], identifiers=sections["source_identifiers"],
                   statements=statements)


def tmdb_request(path, token, **params):
    request = Request(f"https://api.themoviedb.org/3/{path}?{urlencode(params)}", headers={
        "User-Agent": AGENT,
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
    })
    with urlopen(request, timeout=25) as response:
        return json.load(response)


def tmdb_find(name, token):
    data = tmdb_request("search/person", token, query=name, include_adult="true", language="en-US")
    results = []
    for person in data["results"]:
        results.append((str(person["id"]), person["name"], tmdb_person_context(person)))
    return results


def tmdb_person_context(person):
    titles = [credit[{"movie": "title", "tv": "name"}[credit["media_type"]]]
              for credit in person["known_for"]]
    return ", ".join(filter(None, [person.get("known_for_department"), *titles]))


TMDB_TITLE_FIELDS = {
    "movie": ("title", "release_date", "movie"),
    "tv": ("name", "first_air_date", "tvSeries"),
}


def tmdb_title(media, entry):
    name_field, date_field, kind = TMDB_TITLE_FIELDS[media]
    date = entry.get(date_field)
    return (f"tmdb:{media}:{entry['id']}", entry[name_field], kind, int(date[:4]) if date else None)


def tmdb_search(query, token):
    data = tmdb_request("search/multi", token, query=query, language="en-US")
    return [
        (str(entry["id"]), entry["name"], "person", None, tmdb_person_context(entry))
        if entry["media_type"] == "person" else (*tmdb_title(entry["media_type"], entry), "")
        for entry in data["results"]
    ]


def tmdb_read_title(source_id, token):
    _, media, identifier = source_id.split(":")
    data = tmdb_request(f"{media}/{int(identifier)}", token, language="en-US", append_to_response="credits")
    title = tmdb_title(media, data)
    cast = [
        (str(entry["id"]), entry["name"], f"https://{TMDB}/person/{entry['id']}", entry["order"])
        for entry in data["credits"]["cast"]
    ]
    return title, cast, data.get("popularity")


def tmdb_read(person_id, token):
    data = tmdb_request(f"person/{int(person_id)}", token, language="en-US",
                        append_to_response="combined_credits,external_ids")
    details = {label: data[key] for key, label in {
        "place_of_birth": "Birthplace", "known_for_department": "Department",
    }.items() if data.get(key)}
    facts = {label: data[key] for key, label in {
        "biography": "description", "birthday": "birthDate", "deathday": "deathDate",
    }.items() if data.get(key)}
    performer = {"alias_list": data["also_known_as"]} if data.get("also_known_as") else {}
    statements = []
    if gender := data.get("gender"):
        performer["gender"] = {1: "Female", 2: "Male", 3: "Non-binary"}[gender]
        statements.append({"section": "performer", "field": "gender", "value": performer["gender"],
                           "statement": {"gender": gender}})
    external = data["external_ids"]
    identifiers = {host: external[key] for key, host in {
        "imdb_id": "imdb.com", "wikidata_id": "wikidata.org",
    }.items() if external.get(key)}
    if data.get("imdb_id"):
        identifiers["imdb.com"] = data["imdb_id"]
    links = [data["homepage"]] if data.get("homepage") else []
    links.extend(url.format(handle=quote(external[key], safe="")) for key, url in {
        "facebook_id": "https://www.facebook.com/{handle}",
        "instagram_id": "https://www.instagram.com/{handle}/",
        "tiktok_id": "https://www.tiktok.com/@{handle}",
        "twitter_id": "https://x.com/{handle}",
        "youtube_id": "https://www.youtube.com/channel/{handle}",
    }.items() if external.get(key))
    record = profile(data["id"], f"https://{TMDB}/person/{data['id']}", data["name"],
                     details=details, facts=facts, links=links, performer=performer,
                     identifiers=identifiers, statements=statements)
    credits = []
    for role in ("cast", "crew"):
        for entry in data["combined_credits"][role]:
            credits.append({
                "title": tmdb_title(entry["media_type"], entry),
                "role": role, "report": entry,
            })
    record["screen_credits"] = credits
    return record


API_PROVIDERS = {
    WIKIPEDIA: (wikipedia_find, wikipedia_read),
    WIKIDATA: (wikidata_find, wikidata_read),
    TMDB: (tmdb_find, tmdb_read),
}
