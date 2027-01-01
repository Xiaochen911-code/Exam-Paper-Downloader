"""
7-Zip 解压模块
调用本地 7z.exe 实现 rar/zip/7z 等压缩包的解压
"""
import subprocess
from pathlib import Path

from . import config


class SevenZipExtractor:
    def __init__(self, exe_path: str = None):
        self.exe = exe_path or str(config.SEVENZIP_EXE)

    def is_available(self) -> bool:
        return Path(self.exe).exists()

    def extract(self, archive_path: str, dest_dir: str, password: str = None) -> tuple[bool, str]:
        """
        解压压缩包到指定目录
        返回 (是否成功, 输出消息)
        """
        if not Path(archive_path).exists():
            return False, f"压缩包不存在: {archive_path}"

        dest = Path(dest_dir)
        dest.mkdir(parents=True, exist_ok=True)

        cmd = [
            self.exe,
            "x",
            str(archive_path),
            f"-o{str(dest)}",
            "-y",           # 全部 yes
            "-aoa",         # 覆盖所有文件
        ]
        if password:
            cmd.append(f"-p{password}")

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300,
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
            )
            if result.returncode == 0:
                return True, f"解压完成 -> {dest}"
            else:
                # 7z 的某些警告也返回非零，提取末尾输出作为信息
                msg = (result.stderr or result.stdout or "").strip()
                return False, f"解压失败 (code={result.returncode}): {msg[-500:]}"
        except subprocess.TimeoutExpired:
            return False, "解压超时（超过 300 秒）"
        except Exception as e:
            return False, f"解压异常: {e}"

    def list_contents(self, archive_path: str) -> tuple[bool, str]:
        """列出压缩包内容"""
        cmd = [self.exe, "l", str(archive_path)]
        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=30,
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
            )
            return result.returncode == 0, result.stdout
        except Exception as e:
            return False, str(e)
