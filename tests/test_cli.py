from __future__ import annotations

import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

from knowledge_web.cli import InstanceLock


def test_ctrl_c_releases_port_and_instance_lock(tmp_path: Path) -> None:
    root = tmp_path / "knowledge"
    root.mkdir()
    (root / "README.md").write_text("# 退出验收\n", encoding="utf-8")
    config = tmp_path / "config.toml"
    config.write_text('knowledge_root = "knowledge"\nstate_dir = "state"\n', encoding="utf-8")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    for _ in range(2):
        process = subprocess.Popen(
            [sys.executable, "-m", "knowledge_web", "serve", "--config", str(config), "--port", str(port)],
            cwd=Path(__file__).parents[1],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.monotonic() + 10
            with httpx.Client(trust_env=False, timeout=0.5) as client:
                while time.monotonic() < deadline:
                    assert process.poll() is None, "知识库服务在就绪前退出"
                    try:
                        response = client.get(f"http://127.0.0.1:{port}/api/workspace")
                        if response.status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.02)
                else:
                    raise AssertionError("知识库服务未能就绪")
            process.send_signal(signal.SIGINT)
            stdout, stderr = process.communicate(timeout=10)
            assert process.returncode == 130
            assert "知识库服务已停止。" in stderr
            assert "Traceback" not in stdout + stderr
            assert "KeyboardInterrupt" not in stdout + stderr
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=5)

        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", port))
        with InstanceLock(tmp_path / "state"):
            pass
