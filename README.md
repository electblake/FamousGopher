# Famous Gopher

Run `uv run famousgopher` from the project folder on Windows with Google Chrome installed. The mise tasks are `mise run setup`, `mise run start` and `mise run test`.

Check providers, select a Chrome profile, enter one name and search. Sites run in table order. Complete verification and choose the person in the same tab when prompted. The site may open an exact match directly. A failed scan stops the sequence.

IMDb, Famous Birthdays, Babepedia and FreeOnes save individual JSON records under `%LOCALAPPDATA%\FamousGopher\people`. The source and profile ID distinguish records. A repeat scan replaces that source record. Links are reported by the source and ownership is not independently verified.

Select a browser profile to activate it. Double-click to rename. Close the profile's Chrome window before searching. Deleting a session removes its Chrome data after confirmation.

## Windows installer

Run `mise run installer` with Inno Setup 6 installed at `%LOCALAPPDATA%\Programs\Inno Setup 6`. The build uses the version from `pyproject.toml` and dependency hashes from `uv.lock`. Output goes to `dist\installer`.

Setup installs for the current Windows user and creates a Start menu shortcut. Internet access is required for the private Python 3.12.10 runtime and locked packages. Chrome must be installed separately. Uninstall removes the runtime and virtual environment and preserves saved people, settings and browser profiles.
