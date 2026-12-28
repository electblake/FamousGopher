# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.23.0] - 2026-12-28

### Added

- Added Back navigation to restore the previous Graph node and its cached connections without saving them.

## [0.22.0] - 2026-12-28

### Added

- Added temporary cast and credit previews when selecting a Graph node, with an option to add a previewed record.
- Added a saved Graph connection limit that defaults to 12 per node.

### Changed

- Kept Graph focused on added records and the selected node’s connections.
- Ranked credits by title popularity and cast by billing.

## [0.21.0] - 2026-12-28

### Added

- Added Clear Graph to empty the view and start again from selected records.
- Added node menu actions for searching, managing person links, opening title sources, and focusing nodes.

### Changed

- Distinguished people, movies, and TV shows by node shape and color.

### Fixed

- Hid nodes that lose their last connection when a related node is removed from Graph.

## [0.20.0] - 2026-12-28

### Added

- Added in-app TMDB search results for people, movies, and TV shows.
- Added title and cast loading from TMDB and Graph controls for isolation, removal, and depth.

### Changed

- Sized Graph nodes by their visible connections.
- Saved scans directly when the source identifies an existing person or the result has no plausible match.
- Kept the saved TMDB token visible in settings and added a control to hide it.

### Fixed

- Restored Search when Chrome closes during an IMDb scan.

### Removed

- Removed dataset import and library export commands.

## [0.19.0] - 2026-12-23

### Added

- Added TheFamousPeople.com as a source for published profile facts, occupations, and career details.

## [0.18.0] - 2026-12-23

### Added

- Added closable provider settings tabs.
- Added TMDB token setup in Windows Credential Manager and a link to TMDB’s API settings.
- Added a Cancel scan button that restores Search controls.
- Added BodySizeX and Celebrity Inside for published measurements and profile details, with source sections in review.

### Changed

- Reused the active browser profile's Chrome session across browser scans and Open Chrome.

### Fixed

- Resumed IMDb scans after verification when the results contain one exact name match.

## [0.17.0] - 2026-12-23

### Added

- Added Models.com searches and scans for modeling measurements, agencies, biographies, and official links.

## [0.16.0] - 2026-12-23

### Added

- Expanded Babepedia scans to include aliases, origin, appearance, measurements, and published career details.

### Removed

- Removed FreeOnes from Search.

## [0.15.0] - 2026-12-23

### Added

- Expanded IMDb scans to collect full biographies, aliases, birth names, and published birth and death locations.
- Added a Help menu to check for updates, download verified Windows installers, and quit to install them.
- Added `--no-profile` for isolated runs with default settings and a temporary library.

### Changed

- Moved biographies below the other profile properties so long biographies leave the key details visible.

### Fixed

- Fixed startup on macOS and Linux so the app can use the platform's per-user configuration and data directories.

## [0.14.0] - 2026-12-22

### Added

- Added controls to copy and clear the Activity log.

## [0.13.1] - 2026-12-22

### Fixed

- Show when a browser scan is waiting for you to choose a person in Chrome.

## [0.13.0] - 2026-12-22

### Added

- Added TMDB person search, profile scans, and cast and crew credits. Saved cast credits connect people and titles in Graph.

## [0.12.0] - 2026-12-22

### Added

- Added Wikipedia biographies and referenced Wikidata claims as selectable profile sources.

## [0.11.0] - 2026-12-22

### Added

- Collected published Famous Birthdays biography sections and distinguished explicitly published birth countries from birthplaces.

## [0.10.0] - 2026-12-22

### Added

- Added performer identity, appearance, measurements, and career properties to Profile.
- Added editing and source review for official websites and social accounts.

## [0.9.0] - 2026-12-22

### Added

- Kept current profile values stable across scans and grouped equivalent observations with their source evidence.
- Added a review dialog for choosing single or multiple profile values.

## [0.8.0] - 2026-12-22

### Changed

- Used the FamousGopher icon for the app, Windows installer, and shortcuts.
- Replaced the README with the icon, wordmark, and app description. Moved usage instructions to a separate guide.

## [0.7.0] - 2026-12-22

### Changed

- Renamed the Person dock to Profile and preserved its saved position and visibility.
- Replaced rich-text details with a native property list with copyable values and actionable links.

## [0.6.0] - 2026-12-22

### Added

- Added an Add to Graph button and row action for saved people.

### Changed

- Moved the People dock alongside Person and linked mouse and keyboard selection to the profile display.

## [0.5.0] - 2026-12-22

### Added

- Added click-through navigation between cast and credits, with Person details following Graph selection.
- Added source-profile linking for scans and duplicate merges that preserve evidence, links, and cast connections.

### Changed

- Kept provider details in extraction and used person details to distinguish same-name records.

## [0.4.0] - 2026-12-22

### Added

- Added people and titles to Graph from the saved library or local IMDb datasets.
- Added a force-directed cast graph with pan, zoom, and adjustable layout controls.
- Refreshed Graph when Search saved a person while preserving the selected node.

## [0.3.0] - 2026-12-22

### Added

- Added IMDb principal cast and screen credit storage with lookups from people and titles.
- Added a command to back up the SQLite library.

### Changed

- Stored saved people and source-attributed scan history in SQLite.

## [0.2.0] - 2026-12-22

### Added

- Added Search and Graph tabs and a Person dock available from both tabs.
- Kept the Search input intact when a finished scan saved a record and updated the Person dock.

## [0.1.0] - 2026-12-22

### Added

- Added single-person searches across IMDb, Famous Birthdays, Babepedia, and FreeOnes in Google Chrome.
- Added a Providers panel for selecting sites and tracking when each was last used.
- Added persistent Chrome profiles with separate session data.
- Saved biographical details and links in per-source JSON records that can be reopened from Saved people.
- Added a Windows x64 installer with a private Python runtime and a Start menu shortcut.
