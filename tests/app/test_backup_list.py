"""thalamus.app.backup_list: `thal app --backup-list` names what an update of Dr.Thimble must save before it installs
and put back when that fails."""

import json
import logging
import os
import socket
import threading
import time
from pathlib import Path

import pytest

import thalamus
from thalamus import cli
from thalamus.app import instance as instance_module
from thalamus.app import launcher
from thalamus.app.backup_list import LEFT, backup_list
from thalamus.app.instance import open_instance
from thalamus.core.config_edit import write_secret
from thalamus.core.userdb import UserDb


@pytest.fixture
def home(tmp_path, monkeypatch):
    """The user's instance folder of this test, not created; its parent's name is no ASCII."""
    home = tmp_path / "Gärten" / "thalamus"
    monkeypatch.setattr(instance_module, "default_home", lambda: home)
    return home


def filled(home):
    """An instance with what a user keeps in it: the config file, the database and a pasted token."""
    instance = open_instance(None, home=home.resolve())
    write_secret(instance.config_path, "wiki-x-token", "abc")
    UserDb(instance.db_path).close()
    return instance


def listed(found):
    return [Path(p) for kind in ("databases", "files", "folders") for p in found[kind]]


def forgotten(instance):
    """The entries of the instance folder that are neither listed nor left out on purpose."""
    paths = listed(backup_list(instance))
    missing = []
    for entry in instance.home.iterdir():
        name = entry.name.removesuffix("-wal").removesuffix("-shm")
        if name not in LEFT and not any(p == entry.with_name(name) or entry in p.parents for p in paths):
            missing.append(entry.name)
    return missing


def test_the_list_names_what_an_instance_keeps(home):
    instance = filled(home)
    assert backup_list(instance) == {
        "version": 1,
        "build": thalamus.split_version(thalamus.__version__)[1],
        "databases": [str(instance.db_path)],
        "files": [str(instance.config_path)],
        "folders": [str(instance.secrets_dir)],
    }


@pytest.mark.parametrize(
    ("version", "build"),
    [("2.1.1+26l30o11", "26l30o11"), ("2.1.1+26l30o11.dev", "26l30o11.dev"), ("2.1.1", None), ("0+unknown", None)],
)
def test_the_build_is_what_stands_behind_the_plus(home, monkeypatch, version, build):
    monkeypatch.setattr(thalamus, "__version__", version)
    assert backup_list(filled(home))["build"] == build


def test_nothing_in_an_instance_is_forgotten(home, monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as probe:  # never the port of an app the user runs
        port = probe.getsockname()[1]
    home.mkdir(parents=True)
    (home / "thalamus.toml").write_text(f"[server]\nport = {port}\n", encoding="utf-8")
    monkeypatch.setattr(launcher.webbrowser, "open", lambda url: None)
    codes = []
    app = threading.Thread(target=lambda: codes.append(launcher.main(None, None, browser=False)), daemon=True)
    app.start()
    instance = instance_module.locate_instance(None)
    try:
        deadline = time.monotonic() + 20
        while not instance.app_json.exists():
            assert app.is_alive() and time.monotonic() < deadline, "the app did not start"
            time.sleep(0.02)
        assert forgotten(instance) == []  # running: app.json and the database's -wal are there too
    finally:
        assert launcher.main(None, None, quit=True) == 0
        app.join(20)
    assert codes == [0]
    assert forgotten(instance) == []


@pytest.mark.skipif(os.name == "nt", reason="making a symlink needs a right on Windows")
def test_a_config_that_is_a_link_is_listed_by_its_target(home, tmp_path):
    target = tmp_path / "dotfiles" / "my.toml"
    target.parent.mkdir()
    target.write_text("[server]\nport = 8700\n", encoding="utf-8")
    home.mkdir(parents=True)
    (home / "thalamus.toml").symlink_to(target)
    assert backup_list(instance_module.locate_instance(None))["files"] == [str(target.resolve())]


def test_the_command_prints_one_ascii_json_object_and_creates_nothing(home, monkeypatch, capsys):
    def configured(*args, **kwargs):
        raise AssertionError("--backup-list configures no logging")

    monkeypatch.setattr(logging, "basicConfig", configured)
    assert cli.main(["app", "--backup-list"]) == 0
    found = json.loads(capsys.readouterr().out)
    assert (found["databases"], found["files"], found["folders"]) == ([], [], [])
    assert not home.parent.exists()

    instance = filled(home)
    instance.config_path.write_text("not [ toml", encoding="utf-8")  # no path depends on it
    for argv in (
        ["app", "--backup-list"],
        ["--config", str(instance.config_path), "app", "--backup-list"],
        ["app", "--backup-list", "--config", str(instance.config_path)],
    ):
        assert cli.main(argv) == 0
        out, err = capsys.readouterr()
        assert out.isascii() and out.count("\n") == 1 and err == ""
        assert json.loads(out) == backup_list(instance)
    assert not instance.logs_dir.joinpath("thalamus.log").exists() and not instance.app_lock.exists()


def test_a_missing_config_is_an_error(tmp_path, capsys):
    assert cli.main(["app", "--backup-list", "--config", str(tmp_path / "nope.toml")]) == 2
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("thal app: config file not found: ")


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs file modes that hold")
@pytest.mark.parametrize("entry", ["thalamus.db", "secrets", "thalamus.toml"])
def test_what_cannot_be_looked_at_is_an_error_not_left_out(home, tmp_path, capsys, entry):
    instance = filled(home)
    closed = tmp_path / "closed"  # without the x right: what lies in it cannot be looked at
    closed.mkdir()
    (instance.home / entry).rename(closed / entry)
    (instance.home / entry).symlink_to(closed / entry)
    closed.chmod(0o600)
    try:
        assert cli.main(["app", "--backup-list"]) == 2
    finally:
        closed.chmod(0o700)
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("thal app: ") and str(closed / entry) in err


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs file modes that hold")
def test_an_instance_folder_that_cannot_be_entered_is_an_error(home, capsys):
    instance = filled(home)
    home.chmod(0o600)
    try:
        for argv in (["app", "--backup-list"], ["app", "--backup-list", "--config", str(instance.config_path)]):
            assert cli.main(argv) == 2
            out, err = capsys.readouterr()
            assert out == "" and err.startswith("thal app: ")
    finally:
        home.chmod(0o700)


@pytest.mark.skipif(os.name == "nt", reason="making a symlink needs a right on Windows")
def test_a_link_that_leads_nowhere_is_not_there(home):
    instance = filled(home)
    instance.db_path.unlink()
    instance.db_path.symlink_to(instance.config_path / "below-a-file")
    assert backup_list(instance)["databases"] == []


@pytest.mark.parametrize("other", ["--quit", "--url", "--no-browser"])
def test_it_goes_with_no_other_action(other, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["app", "--backup-list", other])
    assert exc.value.code == 2
    assert "not allowed with" in capsys.readouterr().err
