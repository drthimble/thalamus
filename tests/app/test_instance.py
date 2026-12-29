"""thalamus.app.instance: where an instance lives, what opening one creates, the app's secret and the lock per
instance."""

import os
import stat

import pytest

from thalamus.app.instance import (
    CONFIG_NAME,
    HEALTH_NONCE,
    Instance,
    InstanceError,
    default_home,
    health_proof,
    load_or_create_secret,
    locate_instance,
    open_instance,
    read_secret,
    try_lock,
)
from thalamus.app.names import MINIMAL_CONFIG
from thalamus.core.config import load_config


def test_default_home_per_platform(tmp_path):
    assert default_home(platform="darwin", user_home=tmp_path) == tmp_path / "Library/Application Support/thalamus"
    assert default_home(platform="win32", env={"LOCALAPPDATA": str(tmp_path)}) == tmp_path / "thalamus"
    assert default_home(platform="win32", env={}, user_home=tmp_path) == tmp_path / "AppData/Local/thalamus"
    xdg = tmp_path / "xdg"
    assert default_home(platform="linux", env={"XDG_DATA_HOME": str(xdg)}, user_home=tmp_path) == xdg / "thalamus"
    assert default_home(platform="linux", env={}, user_home=tmp_path) == tmp_path / ".local/share/thalamus"


def test_open_creates_minimal_config_once(tmp_path):
    home = tmp_path / "i"
    inst = open_instance(None, home=home)
    assert inst == Instance(home=home, config_path=home / CONFIG_NAME)
    assert inst.config_path.read_text(encoding="utf-8") == MINIMAL_CONFIG
    assert load_config(inst.config_path, clients=False).server.port == 8700
    assert inst.secrets_dir.is_dir() and inst.logs_dir.is_dir() and inst.data_dir == home / "data"
    assert inst.data_dir.is_dir()
    assert (inst.db_path, inst.app_json, inst.app_lock) == (home / "thalamus.db", home / "app.json", home / "app.lock")
    inst.config_path.write_text("# mine\n", encoding="utf-8")
    open_instance(None, home=home)
    assert inst.config_path.read_text(encoding="utf-8") == "# mine\n"


def test_config_folder_is_the_instance(tmp_path):
    folder = tmp_path / "x"
    folder.mkdir()
    config = folder / "t.toml"
    config.write_text("[server]\nport = 8701\n", encoding="utf-8")
    inst = open_instance(str(config))
    assert inst.home == folder.resolve() and inst.config_path == config.resolve()
    assert sorted(p.name for p in folder.iterdir()) == ["data", "logs", "secrets", "t.toml"]
    assert config.read_text(encoding="utf-8") == "[server]\nport = 8701\n"
    with pytest.raises(ValueError, match="config or home, not both"):
        open_instance(str(config), home=tmp_path / "other")


def test_missing_config_is_an_error(tmp_path):
    missing = tmp_path / "missing.toml"
    with pytest.raises(InstanceError) as exc:
        open_instance(str(missing))
    assert str(missing) in str(exc.value)
    assert not missing.exists() and list(tmp_path.iterdir()) == []
    with pytest.raises(InstanceError, match="config file not found: "):
        open_instance(str(tmp_path))  # a folder is no config file


@pytest.mark.skipif(os.name == "nt", reason="Windows makes up a home folder for any ~name")
def test_a_config_whose_tilde_cannot_be_expanded_is_refused():
    with pytest.raises(InstanceError) as exc:
        locate_instance("~nosuchuser-thalamus-test/x")
    assert str(exc.value) == (
        "config file not found: '~nosuchuser-thalamus-test/x': the ~ cannot be expanded (no such user or no home folder)"
    )


def test_locate_instance_creates_nothing(tmp_path):
    home = tmp_path / "x"
    assert locate_instance(None, home=home) == Instance(home=home, config_path=home / CONFIG_NAME)
    assert not home.exists()


def test_instance_id_is_stable_and_differs_per_home(tmp_path):
    a = open_instance(None, home=tmp_path / "a")
    assert len(a.instance_id) == 12 and set(a.instance_id) <= set("0123456789abcdef")
    assert a.instance_id != open_instance(None, home=tmp_path / "b").instance_id
    assert a.instance_id == open_instance(str(a.config_path)).instance_id
    assert a.instance_id == open_instance(None, home=tmp_path / "b" / ".." / "a").instance_id


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_secrets_dir_and_secret_are_private(tmp_path):
    inst = open_instance(None, home=tmp_path)
    assert stat.S_IMODE(inst.secrets_dir.stat().st_mode) == 0o700
    secret = load_or_create_secret(inst)
    assert len(secret) >= 40
    assert stat.S_IMODE((inst.secrets_dir / "app.secret").stat().st_mode) == 0o600
    assert load_or_create_secret(inst) == secret
    assert [p.name for p in inst.secrets_dir.iterdir()] == ["app.secret"]  # no draft left


def test_read_secret_creates_none(tmp_path):
    # What a start without the lock reads, and --quit and --url: a missing secret is None, and nothing is created.
    inst = open_instance(None, home=tmp_path)
    assert read_secret(inst) is None
    assert list(inst.secrets_dir.iterdir()) == []
    secret = load_or_create_secret(inst)
    assert read_secret(inst) == secret
    assert [p.name for p in inst.secrets_dir.iterdir()] == ["app.secret"]  # no draft left


@pytest.mark.skipif(os.name == "nt", reason="a symlink needs a privilege on Windows")
def test_a_dangling_symlink_as_the_secret_file_is_refused(tmp_path):
    # It reads as missing, yet blocks the link into place, and it is never overwritten.
    inst = open_instance(None, home=tmp_path)
    path = inst.secrets_dir / "app.secret"
    path.symlink_to(tmp_path / "gone")
    with pytest.raises(InstanceError, match="app.secret cannot be read, yet it is there"):
        load_or_create_secret(inst)
    assert path.is_symlink() and not (tmp_path / "gone").exists()
    assert [p.name for p in inst.secrets_dir.iterdir()] == ["app.secret"]


def test_empty_secret_is_an_error(tmp_path):
    inst = open_instance(None, home=tmp_path)
    path = inst.secrets_dir / "app.secret"
    path.write_text(" \n", encoding="utf-8")
    with pytest.raises(InstanceError, match="app.secret.* is empty"):
        load_or_create_secret(inst)
    path.write_bytes(b"\xc4\xff\n")
    with pytest.raises(InstanceError) as exc:
        load_or_create_secret(inst)
    assert str(exc.value) == f"{path} is not UTF-8 text"


def test_lock_is_exclusive(tmp_path):
    inst = open_instance(None, home=tmp_path)
    lock = try_lock(inst)
    assert lock is not None
    assert try_lock(inst) is None  # a lock holds per open file, also in one process
    lock.release()
    lock.release()  # a second release is no error
    with try_lock(inst) as again:
        assert again is not None and try_lock(inst) is None
    assert inst.app_lock.exists()  # never deleted: deleting it would lift a lock
    with try_lock(inst) as third:
        assert third is not None


def test_health_proof_depends_on_secret():
    nonce = "0" * 32
    assert HEALTH_NONCE.fullmatch(nonce)
    assert health_proof("a", nonce) != health_proof("b", nonce)
    assert health_proof("a", nonce) == health_proof("a", nonce)
    assert health_proof("a", nonce) != health_proof("a", "1" * 32)


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_what_the_app_creates_is_the_users_alone(tmp_path):
    inst = open_instance(None, home=tmp_path / "home")
    chosen = tmp_path / "chosen"
    chosen.mkdir(mode=0o755)
    (chosen / "thalamus.toml").write_text("", encoding="utf-8")
    other = open_instance(str(chosen / "thalamus.toml"))
    folders = [inst.home, *(p for i in (inst, other) for p in i.home.iterdir() if p.is_dir())]
    assert {stat.S_IMODE(p.stat().st_mode) for p in folders} == {0o700}
    assert stat.S_IMODE(chosen.stat().st_mode) == 0o755  # the user's own folder


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_an_instance_of_an_earlier_version_is_made_private(tmp_path):
    """What is the app's own; a wiki in the folder may be shared on purpose, and the folder of --config is the
    user's."""
    for home, config in ((tmp_path / "home", None), (tmp_path / "chosen", "thalamus.toml")):
        for folder in ("secrets", "logs", "wikis"):
            (home / folder).mkdir(parents=True)
        for file in ("thalamus.toml", "thalamus.db", "thalamus.db-wal"):
            (home / file).write_text("", encoding="utf-8")
        for path in (home, *home.iterdir()):
            path.chmod(0o755 if path.is_dir() else 0o644)
        open_instance(None if config is None else str(home / config), home=home if config is None else None)
        private = {p.name for p in home.iterdir() if stat.S_IMODE(p.stat().st_mode) & 0o077 == 0} - {"data"}
        expected = {"secrets", "logs", "thalamus.db", "thalamus.db-wal"} if config is None else set()
        assert private == expected and stat.S_IMODE(home.stat().st_mode) == 0o755
