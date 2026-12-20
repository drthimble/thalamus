"""The version of Thalamus: its installed metadata, split into the release and the build of the Dr.Thimble package."""

import importlib
import importlib.metadata

import thalamus


def _not_installed(name):
    raise importlib.metadata.PackageNotFoundError(name)


def test_split_version():
    assert thalamus.split_version("2.0.0rc1+26k26p07") == ("2.0.0rc1", "26k26p07")
    assert thalamus.split_version("2.0.0rc1") == ("2.0.0rc1", None)


def test_version_is_the_installed_one():
    assert thalamus.__version__ == importlib.metadata.version(thalamus.DISTRIBUTION)


def test_version_without_metadata(monkeypatch):
    monkeypatch.setattr(thalamus, "__version__", thalamus.__version__)  # restored after the reload below
    monkeypatch.setattr(importlib.metadata, "version", _not_installed)
    assert thalamus.installed_version() == "0+unknown" == thalamus.UNKNOWN_VERSION
    importlib.reload(thalamus)
    assert thalamus.__version__ == "0+unknown"
