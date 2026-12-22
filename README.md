# Famous Gopher

Run `uv run famousgopher` from the project folder on Windows with Google Chrome installed. The mise tasks are `mise run setup`, `mise run start` and `mise run test`.

Check providers, select a Chrome profile, enter one name and search. Sites run in table order. Complete verification and choose the person in the same tab when prompted. The site may open an exact match directly. A failed scan stops the sequence.

IMDb, Famous Birthdays, Babepedia and FreeOnes save profiles in `%LOCALAPPDATA%\FamousGopher\library.sqlite3`. The provider and profile ID identify a source. A repeat scan shows the latest profile and keeps earlier field observations. Links shown from scans are reported by the source.

Select a browser profile to activate it. Double-click to rename. Close the profile's Chrome window before searching. Deleting a session removes its Chrome data after confirmation.

## Screen credits

For personal, non-commercial use, get `title.basics.tsv.gz`, `title.principals.tsv.gz` and `name.basics.tsv.gz` from [IMDb's datasets](https://data.imdb.com/non-commercial-datasets/) and put them in one folder. Pass IMDb title IDs to load their principal cast and name IDs to load titles where those people have a principal cast credit. For example, these IDs select Peaky Blinders and Cillian Murphy.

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
