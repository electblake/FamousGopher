# Famous Gopher

Run `uv run famousgopher` from the project folder on Windows with Google Chrome installed. The mise tasks are `mise run setup`, `mise run start` and `mise run test`.

Check providers, select a Chrome profile, enter one name and search. Sites run in table order. Complete verification and choose the person in the same tab when prompted. The site may open an exact match directly. A failed scan stops the sequence.

To add a source to a saved person, select that person in **People** and search. For an unfamiliar source profile, choose a saved person in **Link scanned profile** or use **Create person**. To combine duplicate records, open the person you want to keep, click **Merge duplicate…**, and choose the other record.

IMDb, Famous Birthdays, Babepedia and FreeOnes save profiles in `%LOCALAPPDATA%\FamousGopher\library.sqlite3`. Open **Review values…** in **Profile** to compare source observations and choose which values appear. Repeat scans keep chosen values and add new evidence. Use **Links…** to manage profile links and review URLs reported by sources.

Famous Birthdays publishes biography sections and birthplace information. The inspected profiles did not expose separately labeled appearance, measurements, anatomy, or career dates.

Search can also collect an English Wikipedia biography or a Wikidata person record. Wikipedia reads the article lead and published infobox fields. Wikidata keeps statement references and the date precision supplied by the source. Both leave unpublished profile fields unset.

Select a browser profile to activate it. Double-click to rename. Close the profile's Chrome window before searching. Deleting a session removes its Chrome data after confirmation.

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

Run the following command to save a consistent copy of the database to `FamousGopher-backup.sqlite3` in the current directory. To restore into a fresh app data directory, close FamousGopher and copy the backup to `%LOCALAPPDATA%\FamousGopher\library.sqlite3` before launching the app.

```powershell
uv run python -m famousgopher.data backup .\FamousGopher-backup.sqlite3
```

With the Windows installer, replace `uv run python` in these commands with `& "$env:LOCALAPPDATA\FamousGopher\venv\Scripts\python.exe"` in PowerShell.

## Windows installer

Run `mise run installer` with Inno Setup 6 installed at `%LOCALAPPDATA%\Programs\Inno Setup 6`. The build uses the version from `pyproject.toml` and dependency hashes from `uv.lock`. Output goes to `dist\installer`.

Setup installs for the current Windows user and creates a Start menu shortcut. Internet access is required for the private Python 3.12.10 runtime and locked packages. Chrome must be installed separately. Uninstall removes the runtime and virtual environment and preserves saved people, settings and browser profiles.
