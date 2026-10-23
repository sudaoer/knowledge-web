from pathlib import Path
import socket

import pytest

from knowledge_web.cli import InstanceLock
from knowledge_web.config import AppConfig, check_password, load_config, select_port, set_password


def test_config_paths_are_relative_to_config_file(tmp_path: Path) -> None:
    root = tmp_path / "content"
    root.mkdir()
    path = tmp_path / "settings.toml"
    path.write_text('knowledge_root = "content"\npdf2html_root = "pdf2html"\nreadonly_roots = ["reports"]\n')
    config = load_config(path)
    assert config.knowledge_root == root
    assert config.pdf2html_root == tmp_path / "pdf2html"
    assert config.readonly_roots == [tmp_path / "reports"]
    assert config.state_dir == tmp_path / ".state"


def test_random_port_is_available_and_persisted(tmp_path: Path) -> None:
    config = AppConfig(tmp_path, tmp_path / "state")
    first = select_port(config)
    assert 49152 <= first <= 65535
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", first))
    assert select_port(config) == first
    assert (config.state_dir / "settings.json").stat().st_mode & 0o777 == 0o600


def test_duplicate_service_instances_are_rejected(tmp_path: Path) -> None:
    with InstanceLock(tmp_path):
        with pytest.raises(ValueError, match="已经运行"):
            with InstanceLock(tmp_path):
                pass
    with InstanceLock(tmp_path):
        pass


def test_password_is_hashed_and_verifiable(tmp_path: Path) -> None:
    config = AppConfig(tmp_path, tmp_path / "state")
    password = "local-password-for-test"
    set_password(config, password)
    stored = (config.state_dir / "auth.json").read_text()
    assert password not in stored
    assert check_password(config, password)
    assert not check_password(config, "wrong-password")
    with pytest.raises(ValueError, match="12"):
        set_password(config, "short")
