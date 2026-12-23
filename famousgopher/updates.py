"""Read published releases and download verified Windows installers."""
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

from .paths import APP_NAME, directories


REPOSITORY = "electblake/FamousGopher"
LATEST_RELEASE = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"


def fetch(url, accept="application/octet-stream"):
    return urlopen(Request(url, headers={"Accept": accept, "User-Agent": APP_NAME}), timeout=30)


def version_key(version):
    major, minor, patch = map(int, version.split("."))
    return major, minor, patch


def installer_name(version):
    return f"FamousGopher-Windows-x64-Setup-{version}.exe"


def check_release(installed_version):
    with fetch(LATEST_RELEASE, "application/vnd.github+json") as response:
        release = json.load(response)
    latest = release["tag_name"].removeprefix("v")
    result = {"version": latest, "available": version_key(latest) > version_key(installed_version)}
    if result["available"] and sys.platform == "win32" and platform.machine().lower() in {"amd64", "x86_64"}:
        asset = next(asset for asset in release["assets"] if asset["name"] == installer_name(latest))
        result["digest"] = asset["digest"]
    return result


def download_release(version, expected_digest):
    version = ".".join(map(str, version_key(version)))
    name = installer_name(version)
    url = f"https://github.com/{REPOSITORY}/releases/download/v{version}/{name}"
    cache = directories.user_cache_path / "updates"
    cache.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=cache) as folder:
        partial = Path(folder) / "installer.part"
        with fetch(url) as response, partial.open("xb") as output:
            shutil.copyfileobj(response, output)
        with partial.open("rb") as installer:
            digest = "sha256:" + hashlib.file_digest(installer, "sha256").hexdigest()
        if digest != expected_digest:
            raise ValueError(f"Installer checksum mismatch for {name}")
        return str(partial.replace(cache / name))


def install_after_exit(installer):
    import _winapi

    # Setup replaces the private Python runtime. Wait for both launcher processes as well as the app.
    pids = [os.getpid()]
    if "FAMOUSGOPHER_LAUNCHER_PID" in os.environ:
        pids.extend((os.getppid(), int(os.environ["FAMOUSGOPHER_LAUNCHER_PID"])))
    command = """
$ErrorActionPreference = 'Stop'
foreach ($handle in $env:FAMOUSGOPHER_EXIT_HANDLES.Split(',')) {
    $wait = [System.Threading.EventWaitHandle]::new($false, 'AutoReset')
    $wait.SafeWaitHandle = [Microsoft.Win32.SafeHandles.SafeWaitHandle]::new([IntPtr][long]$handle, $true)
    $wait.WaitOne() | Out-Null
    $wait.Dispose()
}
Start-Process -FilePath $env:FAMOUSGOPHER_INSTALLER
"""
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    with ExitStack() as stack:
        handles = []
        for pid in dict.fromkeys(pids):
            handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, True, pid)
            stack.callback(_winapi.CloseHandle, handle)
            handles.append(handle)
        startup = subprocess.STARTUPINFO()
        startup.lpAttributeList = {"handle_list": handles}
        subprocess.Popen(
            [str(powershell), "-NoProfile", "-NonInteractive", "-Command", command],
            startupinfo=startup,
            close_fds=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
            cwd=Path(installer).parent,
            env={**os.environ, "FAMOUSGOPHER_INSTALLER": installer,
                 "FAMOUSGOPHER_EXIT_HANDLES": ",".join(map(str, handles))},
        )


if __name__ == "__main__":
    action, *arguments = sys.argv[1:]
    operation = {"check": check_release, "download": download_release}[action]
    print(json.dumps(operation(*arguments)))
