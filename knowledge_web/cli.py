"""知识库服务的本地启动入口。"""
from __future__ import annotations

import argparse
import fcntl
import getpass
import socket
from pathlib import Path
from typing import TextIO

import uvicorn

from .config import load_config, select_port, set_password


class InstanceLock:
    def __init__(self, state_dir: Path) -> None:
        state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.stream: TextIO = (state_dir / "service.lock").open("a+")

    def __enter__(self) -> InstanceLock:
        try:
            fcntl.flock(self.stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self.stream.close()
            raise ValueError("同一配置的知识库服务已经运行") from exc
        return self

    def __exit__(self, *_args: object) -> None:
        fcntl.flock(self.stream.fileno(), fcntl.LOCK_UN)
        self.stream.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="本地知识库与论文批注工具")
    parser.add_argument("command", choices=["serve", "set-password"], nargs="?", default="serve")
    parser.add_argument("--config", type=Path, help="本地 TOML 配置")
    parser.add_argument("--port", type=int, help="指定监听端口；默认随机选择并保存")
    parser.add_argument("--lan", action="store_true", help="允许局域网 IP 访问，需要预先设置口令")
    args = parser.parse_args()
    try:
        config = load_config(args.config)
        if args.command == "set-password":
            password = getpass.getpass("个人访问口令（至少 12 个字符）：")
            if password != getpass.getpass("再次输入："):
                raise ValueError("两次口令不一致")
            set_password(config, password)
            print("访问口令已保存。")
            return
        config.lan = bool(args.lan)
        config.host = "0.0.0.0" if config.lan else "127.0.0.1"
        config.port = args.port
        if config.lan and not (config.state_dir / "auth.json").is_file():
            raise ValueError("启用局域网访问前，请运行 pixi run python -m knowledge_web set-password")
        with InstanceLock(config.state_dir):
            port = select_port(config)
            # 将已绑定 socket 交给服务器，避免端口探测与实际监听之间的竞争。
            with socket.socket() as listener:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    listener.bind((config.host, port))
                except OSError as exc:
                    raise ValueError(f"端口 {port} 已被占用，请使用 --port 指定其他端口") from exc
                listener.listen(128)
                from .server import create_app
                app = create_app(config)
                print(f"知识库已就绪：http://127.0.0.1:{port}/", flush=True)
                if config.lan:
                    print(f"局域网访问：使用本机的局域网 IP 和端口 {port}，并输入个人口令。", flush=True)
                uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False)).run(sockets=[listener])
    except KeyboardInterrupt:
        parser.exit(130, "知识库服务已停止。\n")
    except (ValueError, OSError) as exc:
        parser.exit(1, f"启动失败：{exc}\n")


if __name__ == "__main__":
    main()
