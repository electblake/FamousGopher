"""Per-user storage shared by the application and library commands."""
from platformdirs import PlatformDirs


APP_NAME = "FamousGopher"
directories = PlatformDirs(APP_NAME, appauthor=False, ensure_exists=True)
