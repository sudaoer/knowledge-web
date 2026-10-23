"""本地配置、端口和会话凭据。"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import socket
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast


@dataclass
class AppConfig:
    knowledge_root: Path
    state_dir: Path
    pdf2html_root: Path | None = None
    readonly_roots: list[Path] = field(default_factory=list[Path])
    host: str = "127.0.0.1"
    port: int | None = None
    lan: bool = False

    @property
    def workspace_id(self) -> str:
        return hashlib.sha256(str(self.knowledge_root.resolve()).encode()).hexdigest()[:20]


def load_config(path: Path | None = None) -> AppConfig:
    config_path = (path or Path("knowledge-web.local.toml")).resolve()
    base = config_path.parent
    raw: dict[str, object] = {}
    if config_path.exists():
        with config_path.open("rb") as stream:
            raw = cast(dict[str, object], tomllib.load(stream))

    def local_path(value: object, name: str) -> Path:
        if not isinstance(value, str) or not value:
            raise ValueError(f"配置 {name} 必须为非空路径")
        candidate = Path(value).expanduser()
        return (base / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()

    root = local_path(raw.get("knowledge_root", "../../knowledge"), "knowledge_root")
    if not root.is_dir():
        raise ValueError(f"知识库目录不存在：{root}，请配置 knowledge_root")
    state = local_path(raw.get("state_dir", ".state"), "state_dir")
    pdf_value = raw.get("pdf2html_root")
    pdf_root = local_path(pdf_value, "pdf2html_root") if pdf_value else None
    allowed = raw.get("readonly_roots", [])
    if not isinstance(allowed, list):
        raise ValueError("readonly_roots 必须为路径列表")
    roots = [local_path(item, "readonly_roots") for item in cast(list[object], allowed)]
    return AppConfig(root, state, pdf_root, roots)


def write_private_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            os.chmod(temporary, 0o600)
            json.dump(payload, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_private_json(path: Path) -> dict[str, object]:
    if not path.exists():
        return {}
    value: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"本地配置损坏：{path.name}")
    return cast(dict[str, object], value)


def select_port(config: AppConfig) -> int:
    settings_file = config.state_dir / "settings.json"
    settings = read_private_json(settings_file)
    previous = settings.get("port")
    if config.port is not None:
        if not 1 <= config.port <= 65535:
            raise ValueError("端口必须在 1 至 65535 之间")
        return config.port
    if isinstance(previous, int) and 49152 <= previous <= 65535:
        return previous
    for _ in range(100):
        port = 49152 + secrets.randbelow(16384)
        with socket.socket() as probe:
            try:
                probe.bind((config.host, port))
            except OSError:
                continue
        settings["port"] = port
        write_private_json(settings_file, settings)
        return port
    raise ValueError("没有找到可用端口")


def set_password(config: AppConfig, password: str) -> None:
    if len(password) < 12:
        raise ValueError("访问口令至少需要 12 个字符")
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    write_private_json(config.state_dir / "auth.json", {"salt": salt, "digest": digest})


def check_password(config: AppConfig, password: str) -> bool:
    auth = read_private_json(config.state_dir / "auth.json")
    salt, expected = auth.get("salt"), auth.get("digest")
    if not isinstance(salt, str) or not isinstance(expected, str):
        return False
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return secrets.compare_digest(digest, expected)
