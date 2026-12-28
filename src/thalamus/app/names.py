"""What instance.py and running.py need of Thalamus alone; both files are the same in Spine and Colliculus."""

from __future__ import annotations

from pathlib import Path

DIR_NAME = "thalamus"  # the instance folder's name below the user's data folder
CONFIG_NAME = "thalamus.toml"
LOG_NAME = "thalamus.log"  # the app log in logs/: the launcher writes it, the page Log reads it
FOLDERS = ("logs", "data")  # what an instance has besides secrets/
PRIVATE = ("thalamus.db*",)  # what else no other user of the computer may read
COMMAND = "thalamus app"
APP_NAME = "thalamus"  # in its messages and in the answer of GET /health
NOT_FOUND = "config file not found: "
MINIMAL_CONFIG = (
    "# thalamus.toml of this instance, created by `thalamus app`; its pages edit this file and keep\n"
    "# your comments.\n"
    "[server]\n"
    "port = 8700\n"
)


def minimal_config(home: Path) -> str:
    return MINIMAL_CONFIG


class OwnPaths:
    home: Path

    @property
    def data_dir(self) -> Path:
        return self.home / "data"

    @property
    def db_path(self) -> Path:
        """The app's database: users, groups and the hashes of their tokens."""
        return self.home / "thalamus.db"
