"""
aria2 RPC 客户端模块
通过 JSON-RPC 与本地 aria2c 进程通信，实现多线程加速下载
"""
import json
import subprocess
import time
from typing import Optional
import requests

from . import config


class Aria2Client:
    """aria2 JSON-RPC 客户端"""

    def __init__(self, host: str = None, port: int = None, secret: str = None):
        cfg = config.load_config()
        self.host = host or cfg["aria2_rpc_host"]
        self.port = port or cfg["aria2_rpc_port"]
        self.secret = secret if secret is not None else cfg["aria2_rpc_secret"]
        self.rpc_url = f"http://{self.host}:{self.port}/jsonrpc"
        self._server_proc: Optional[subprocess.Popen] = None
        self._req_id = 0

    # ---------- 内部 RPC 调用 ----------
    def _call(self, method: str, params: list = None) -> dict:
        self._req_id += 1
        payload = {
            "jsonrpc": "2.0",
            "method": method,
            "id": self._req_id,
            "params": [],
        }
        if self.secret:
            payload["params"].append(f"token:{self.secret}")
        if params:
            payload["params"].extend(params)
        resp = requests.post(self.rpc_url, json=payload, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        if "error" in data:
            raise RuntimeError(f"aria2 错误: {data['error'].get('message', data['error'])}")
        return data.get("result")

    # ---------- 服务器管理 ----------
    def is_server_alive(self) -> bool:
        """检测 aria2 RPC 服务是否已经在运行"""
        try:
            self._call("aria2.getVersion")
            return True
        except Exception:
            return False

    def start_server(self, download_dir: str = None) -> bool:
        """启动本地 aria2c 作为 RPC 服务"""
        if self.is_server_alive():
            return True

        cfg = config.load_config()
        download_dir = download_dir or cfg["download_dir"]
        config.ensure_dirs()

        cmd = [
            str(config.ARIA2_EXE),
            "--enable-rpc",
            f"--rpc-listen-port={self.port}",
            "--rpc-allow-origin-all",
            f"--dir={download_dir}",
            # ===== 硬件/网络加速参数 =====
            "--max-concurrent-downloads=16",    # 同时下载 16 个任务（原 10）
            "--split=32",                       # 单任务分 32 片（原 16）
            "--max-connection-per-server=32",    # 每服务器最多 32 连接（原 16）
            "--min-split-size=2M",              # 最小分块 2MB（原 1MB）
            "--max-overall-download-limit=0",   # 不限速（0 = 不限）
            "--max-overall-upload-limit=0",
            # ===== 断点续传 & 磁盘优化 =====
            "--continue=true",
            "--file-allocation=falloc",         # 预分配磁盘空间（falloc 比 none 更快）
            "--auto-file-renaming=false",
            "--allow-overwrite=true",
            "--check-integrity=false",          # 关闭完整性校验（加快启动）
            # ===== 超时 & 重试 =====
            "--connect-timeout=30",
            "--timeout=60",
            "--max-tries=5",
            "--retry-wait=2",
            "--quiet",
        ]
        try:
            self._server_proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
            )
            # 等待服务启动
            for _ in range(30):
                if self.is_server_alive():
                    return True
                time.sleep(0.5)
            return False
        except Exception as e:
            print(f"启动 aria2c 失败: {e}")
            return False

    def stop_server(self):
        """停止本地启动的 aria2c 进程"""
        if self._server_proc and self._server_proc.poll() is None:
            try:
                self._server_proc.terminate()
            except Exception:
                pass
        self._server_proc = None

    # ---------- 下载任务 ----------
    def add_uri(self, uris: list, out_filename: str = None, directory: str = None,
                referer: str = None) -> str:
        """添加下载任务，返回 gid"""
        options = {}
        if out_filename:
            options["out"] = out_filename
        if directory:
            options["dir"] = directory
        if referer:
            # 防盗链：带上详情页作为 Referer
            options["referer"] = referer
            options["header"] = [
                f"Referer: {referer}",
                "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
            ]
        params = [uris]
        if options:
            params.append(options)
        return self._call("aria2.addUri", params)

    def tell_status(self, gid: str) -> dict:
        """查询单个任务状态"""
        return self._call("aria2.tellStatus", [gid])

    def tell_active(self) -> list:
        """正在下载的任务列表"""
        return self._call("aria2.tellActive", [])

    def tell_waiting(self, offset: int = 0, num: int = 20) -> list:
        return self._call("aria2.tellWaiting", [offset, num])

    def tell_stopped(self, offset: int = 0, num: int = 20) -> list:
        return self._call("aria2.tellStopped", [offset, num])

    def remove(self, gid: str):
        return self._call("aria2.remove", [gid])

    def pause(self, gid: str):
        return self._call("aria2.pause", [gid])

    def unpause(self, gid: str):
        return self._call("aria2.unpause", [gid])

    def remove_download_result(self, gid: str):
        return self._call("aria2.removeDownloadResult", [gid])

    @staticmethod
    def parse_status(s: dict) -> dict:
        """将 aria2 状态字典转换为友好字典"""
        try:
            total = int(s.get("totalLength", 0))
            completed = int(s.get("completedLength", 0))
            speed = int(s.get("downloadSpeed", 0))
            progress = (completed / total * 100) if total > 0 else 0.0
            files = s.get("files", [])
            path = files[0].get("path", "") if files else ""
            return {
                "gid": s.get("gid", ""),
                "status": s.get("status", ""),   # active/waiting/paused/error/complete/removed
                "progress": progress,
                "completed": completed,
                "total": total,
                "speed": speed,
                "path": path,
                "filename": path.split("\\")[-1].split("/")[-1] if path else "",
                "error": s.get("errorMessage", ""),
            }
        except Exception:
            return {}
