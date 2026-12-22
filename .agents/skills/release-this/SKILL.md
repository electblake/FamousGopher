---
name: release-this
description: Build, commit, tag, and publish the next FamousGopher Windows release on GitHub with Keep a Changelog notes, the installer, and its SHA-256 checksum. Use for a request to ship FamousGopher. Building an installer or editing this skill alone does not authorize publishing.
---

# Release This

Run from the FamousGopher root in PowerShell. An instruction to run `$release-this` authorizes the release commit, tag, push, and GitHub release. Respect any narrower scope in the request. Stop on the first failed operation and report the command, original failure, and any completed remote changes. Never force-push, move a tag, overwrite assets, or retry publication.

## Establish the target

- Inspect Git status, staged and unstaged changes, untracked files, remotes, current branch, and `gh auth status`. Resolve the exact GitHub owner and repository from the project's origin or an explicit user target. Verify with `gh repo view`. Keep the owner and repository in `$repo` as `OWNER/FamousGopher`.
- For a first release from an unversioned folder, establish the intended destination first. For an authorized new repository, use `git init -b main` and `gh repo create` with the specified owner, visibility, `--source .` and `--remote origin`. Never infer a public destination or create a repository from a name match. If no target has been established, report that blocker before mutation.
- For an existing repository, fetch tags and inspect `gh release list --repo $repo`, the remote default branch, and changes since the last release. Release the up-to-date default branch unless the user explicitly selected another branch. Preserve unrelated local changes and staging. Exclude secrets, personal data, browser profiles, generated builds and virtual environments. Stop if unrelated local work would enter the build or commit.

## Prepare the version

1. Compare the latest published version, tags, `CHANGELOG.md`, and `[project].version` in `pyproject.toml`. Honor an explicit new version. For the first release use the project's initial version. Otherwise use an already prepared higher version or increment from the latest release by SemVer impact (breaking change, feature, or fix). Use bare `X.Y.Z` for `$version` and `vX.Y.Z` for `$tag`. Check for an existing target tag or release before proceeding.
2. Read and follow [keepachangelog](~/.skills-manager/skills/keepachangelog/SKILL.md). If missing, initialize the changelog from the repository root with `pwsh -File ~/.skills-manager/skills/keepachangelog/scripts/init_changelog.ps1`. Replace the template's sample bullet. Reconcile Unreleased with the actual release diff, including intended local changes. For an initial release review the shipped functionality.
3. Move the entries under `## [X.Y.Z] - YYYY-MM-DD` using the local release date. Keep Unreleased first, retain the existing preamble and reference links, and validate the categories and descending versions. Save only the new section's category headings and bullets to `build/release-notes.md` as UTF-8 for GitHub. Create the build directory first.
4. Set the project version and run `uv lock`. Inspect the lockfile diff. Run `uv sync --locked`, `mise run test`, then `mise run installer` as separate operations. Confirm the built wheel metadata and installer product version match the release. Use the exact versioned file, never a wildcard.

```powershell
$tag = "v$version"
$installer = "dist/installer/FamousGopher-Windows-x64-Setup-$version.exe"
$checksum = "$installer.sha256"
$hash = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash
"$hash  $(Split-Path -Leaf $installer)" | Set-Content -LiteralPath $checksum -Encoding ascii
```

## Commit and publish

Stage the reviewed release paths explicitly, including the changelog, project metadata, lockfile and intended project changes. Review `git diff --cached` and `git diff --cached --check`. Keep the installer, checksum and generated notes out of Git. Set `$branch` to the verified release branch. Run each command separately and check its result before continuing.

```powershell
git commit -m "Release FamousGopher $tag"
$commit = git rev-parse HEAD
git tag -a $tag $commit -m "FamousGopher $tag"
git push --atomic origin "HEAD:refs/heads/$branch" "refs/tags/$tag"
gh release create $tag $installer $checksum --repo $repo --verify-tag --title "FamousGopher $tag" --notes-file build/release-notes.md
gh release view $tag --repo $repo --json url,tagName,isDraft,assets,body
git ls-remote origin "refs/heads/$branch" "refs/tags/$tag^{}"
```

Verify the branch and peeled tag point to the release commit, the release is published, the notes match, and both assets have the expected names and sizes. Report the release URL, version, commit, installer link, checksum and test result.
