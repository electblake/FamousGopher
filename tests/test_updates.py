import hashlib
import io
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from famousgopher import app, updates


class UpdateTests(unittest.TestCase):
    def test_check_compares_versions_and_selects_the_versioned_windows_installer(self):
        digest = "sha256:" + "a" * 64
        release = {"tag_name": "v0.10.0", "assets": [
            {"name": "FamousGopher-Windows-x64-Setup-0.10.0.exe.sha256"},
            {"name": "FamousGopher-Windows-x64-Setup-0.10.0.exe", "digest": digest},
        ]}
        encoded = json.dumps(release).encode()
        with patch.object(updates, "fetch", side_effect=lambda *args: io.BytesIO(encoded)), patch.object(
            updates.sys, "platform", "win32"
        ), patch.object(updates.platform, "machine", return_value="AMD64"):
            self.assertEqual(updates.check_release("0.9.0"),
                             {"version": "0.10.0", "available": True, "digest": digest})
            self.assertEqual(updates.check_release("0.10.0"),
                             {"version": "0.10.0", "available": False})
        with patch.object(updates, "fetch", return_value=io.BytesIO(encoded)), patch.object(
            updates.sys, "platform", "linux"
        ):
            self.assertEqual(updates.check_release("0.9.0"),
                             {"version": "0.10.0", "available": True})

    def test_only_verified_downloads_are_named_as_installers(self):
        payload = b"fixture installer"
        digest = "sha256:" + hashlib.sha256(payload).hexdigest()
        with TemporaryDirectory() as folder, patch.object(
            updates, "directories", SimpleNamespace(user_cache_path=Path(folder))
        ), patch.object(updates, "fetch", side_effect=lambda url: io.BytesIO(payload)) as fetch:
            with self.assertRaisesRegex(ValueError, "Installer checksum mismatch"):
                updates.download_release("0.10.0", "sha256:" + "a" * 64)
            self.assertEqual(list((Path(folder) / "updates").iterdir()), [])
            installer = Path(updates.download_release("0.10.0", digest))
            self.assertEqual(installer.name, "FamousGopher-Windows-x64-Setup-0.10.0.exe")
            self.assertEqual(installer.read_bytes(), payload)
            fetch.assert_called_with("https://github.com/electblake/FamousGopher/releases/download/"
                                     "v0.10.0/FamousGopher-Windows-x64-Setup-0.10.0.exe")


class LaunchTests(unittest.TestCase):
    def test_no_profile_does_not_read_or_write_persistent_settings_or_data(self):
        def run(window_app, root, settings, credentials):
            self.assertTrue(root.is_dir())
            roots.append(root)
            self.assertFalse(settings.contains("geometry"))
            self.assertFalse(settings.value("enabled/imdb", False, type=bool))
            settings.setValue("geometry", b"temporary")
            self.assertEqual(settings.value("geometry"), b"temporary")
            self.assertIsNone(credentials.read())
            credentials.save("fixture")
            (root / "library.sqlite3").write_bytes(b"temporary")
            return 0, None

        roots = []
        with patch.object(sys, "argv", ["famousgopher", "--no-profile", "-style", "Fusion"]), patch.object(
            sys, "platform", "linux"
        ), patch.object(app, "directories", object()), patch.object(app, "QApplication") as application, patch.object(
            app, "run_window", side_effect=run
        ):
            with self.assertRaises(SystemExit) as exited:
                app.main()
        self.assertEqual(exited.exception.code, 0)
        application.assert_called_once_with(["famousgopher", "-style", "Fusion"])
        self.assertFalse(roots[0].exists())
