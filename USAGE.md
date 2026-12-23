# Famous Gopher

Run `uv run famousgopher` from the project folder. Provider scans use Google Chrome. The mise tasks are `mise run setup`, `mise run start` and `mise run test`.

Run `uv run famousgopher --no-profile` for a demo or test run with default settings and an empty temporary library. Settings stay in memory. The temporary library and browser profiles are removed on exit.

FamousGopher uses the platform's per-user configuration directory for `settings.ini` and its per-user data directory for `library.sqlite3` and the default `profiles` folder.

| Platform | Configuration | Data |
| --- | --- | --- |
| Windows | `%LOCALAPPDATA%\FamousGopher` | `%LOCALAPPDATA%\FamousGopher` |
| macOS | `~/Library/Application Support/FamousGopher` | `~/Library/Application Support/FamousGopher` |
| Linux | `$XDG_CONFIG_HOME/FamousGopher` (default `~/.config/FamousGopher`) | `$XDG_DATA_HOME/FamousGopher` (default `~/.local/share/FamousGopher`) |

Open **Help → Check for updates…** to check GitHub for a release. When a newer Windows x64 installer is available, use **Download update**, then **Quit and install** after the download is verified.

Check providers, select a Chrome profile, enter one name and search. Sites run in table order. Complete verification and choose the person in the same tab when prompted. The site may open an exact match directly. A failed scan stops the sequence.

To add a source to a saved person, select that person in **People** and search. For an unfamiliar source profile, choose a saved person in **Link scanned profile** or use **Create person**. To combine duplicate records, open the person you want to keep, click **Merge duplicate…**, and choose the other record.

Search saves profiles in `library.sqlite3`. Open **Review values…** in **Profile** to compare source observations and choose which values appear. Repeat scans keep chosen values and add new evidence. Use **Links…** to manage profile links and review URLs reported by sources.

IMDb reads the selected name page, its Personal details, and its Biography page. It keeps the published name disambiguation, aliases and nicknames, birth name, dates and places of birth or death, height with its original units, professions, biographies, and official links. The audited public sections expose no structured fields for standalone country or citizenship, gender, ethnicity, skin, hair or eye color, tattoos, piercings, weight, body measurements, anatomy, or career start and end dates. The scanner does not infer those properties from ancestry, photographs, or narrative text.

Famous Birthdays publishes biography sections and birthplace information. The inspected profiles did not expose separately labeled appearance, measurements, anatomy, or career dates.

Babepedia collects published aliases, birth and death dates, birthplace, nationality, professions, ethnicity, appearance, measurements, breast augmentation status, and career dates. Tattoos, piercings, and skin color are collected when explicitly labeled. The inspected profiles did not expose separate gender, disambiguation, country, skin color, penis length, or circumcision fields. Official URLs go to link review. An IMDb name ID is retained as evidence for matching people.

Select the intended Models.com result in Chrome. The collector reads the profile’s nationality, hair and eye color, height, bust, waist, hips, shoe size, agencies, and biography when present. Measurements appear once, with both published unit views retained as evidence. Social account URLs go to link review. The inspected profiles lacked structured aliases, disambiguation, gender, ethnicity, standalone country, birthplace, birth and death dates, skin color, tattoos, piercings, weight, anatomy, and career start or end dates.

Search can also collect an English Wikipedia biography or a Wikidata person record. Wikipedia reads the article lead and published infobox fields. Wikidata keeps statement references and the date precision supplied by the source. Both leave unpublished profile fields unset.

To use TMDB on Windows, open **TMDB Settings** from the Providers dock. Use **Get API Key** to open TMDB’s API settings, then enter the **API Read Access Token** and click **Save**. FamousGopher keeps the token in Windows Credential Manager. Enable **TMDB**, enter a name, and select the intended person. The app reads the biography, dates, birthplace, aliases, gender and department from the person record, sends its website and social accounts to link review, and adds movie and TV cast connections to Graph. Crew reports are saved with the scan.

The documented person endpoints do not publish citizenship, ethnicity, skin, hair or eye color, height, weight, measurements, anatomy, tattoos, piercings or career start and end dates as structured fields.

TMDB attribution is available from **About TMDB** in the provider row’s context menu. [TMDB logo by Travis Bell](https://commons.wikimedia.org/wiki/File:Tmdb.new.logo.svg), used unmodified under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).

Select a browser profile to activate it. Double-click to rename. Browser scans and **Open Chrome** reuse the same Chrome window and profile. Close that window to switch profiles. Deleting a session removes its Chrome data after confirmation.

## Screen credits

Open Graph and use **Add…** to find people or titles already in your library. For personal, non-commercial use, put `title.basics.tsv.gz`, `title.principals.tsv.gz` and `name.basics.tsv.gz` from [IMDb's datasets](https://data.imdb.com/non-commercial-datasets/) in one folder. Open **Find more…**, choose the **Dataset folder…**, and search. Selecting a title loads its principal cast. Selecting a person loads the movies and shows where they have a principal cast credit.

Select nodes in Graph or choose a connected record from **Main cast** or **Credits**. Person selections update **Profile**.

To focus a saved person in Graph, select the person in **People** and click **Add to Graph**. The same action is available by right-clicking the person’s row.

You can also import by IMDb ID from PowerShell. These IDs select Peaky Blinders and Cillian Murphy.

```powershell
uv run python -m famousgopher.data import-credits C:\IMDb tt2442560 nm0614165
```

Information courtesy of IMDb (https://www.imdb.com). Used with permission.

## Library backup

Run the following command to save a consistent copy of the database to `FamousGopher-backup.sqlite3` in the current directory. To restore into a fresh app data directory, close FamousGopher and copy the backup into that directory as `library.sqlite3` before launching the app.

```powershell
uv run python -m famousgopher.data backup .\FamousGopher-backup.sqlite3
```

With the Windows installer, replace `uv run python` in these commands with `& "$env:LOCALAPPDATA\FamousGopher\venv\Scripts\python.exe"` in PowerShell.

## Windows installer

Run `mise run installer` with Inno Setup 6 installed at `%LOCALAPPDATA%\Programs\Inno Setup 6`. The build uses the version from `pyproject.toml` and dependency hashes from `uv.lock`. Output goes to `dist\installer`.

Setup installs for the current Windows user and creates a Start menu shortcut. Internet access is required for the private Python 3.12.10 runtime and locked packages. Chrome must be installed separately. Uninstall removes the runtime and virtual environment and preserves saved people, settings and browser profiles.
