"""
配置管理模块
集中管理路径、常量和设置
"""
import os
import json
from pathlib import Path

# 项目根目录
BASE_DIR = Path(__file__).resolve().parent.parent

# 资源路径
ARIA2_EXE = BASE_DIR / "aria2" / "aria2c.exe"
SEVENZIP_EXE = BASE_DIR / "7z.exe"

# 数据目录
DATA_DIR = BASE_DIR / "data"
DOWNLOAD_DIR = BASE_DIR / "downloads"
EXTRACT_DIR = BASE_DIR / "extracted"
DB_PATH = DATA_DIR / "papers.db"
CONFIG_PATH = DATA_DIR / "config.json"

# 默认配置
DEFAULT_CONFIG = {
    "aria2_rpc_host": "127.0.0.1",
    "aria2_rpc_port": 6800,
    "aria2_rpc_secret": "",
    "aria2_max_concurrent": 16,
    "aria2_split": 32,
    "aria2_max_conn_per_server": 32,
    "download_dir": str(DOWNLOAD_DIR),
    "extract_dir": str(EXTRACT_DIR),
    # ===== 界面设置 =====
    "theme_mode": "light",           # light / dark / auto
    "theme_color": "#0067c0",        # 主题色
    "font_size": 13,                 # 字号
    "ui_scale": 1.6,                 # 界面缩放
    "opengl_accel": True,            # 硬件加速
    "paper_sources": [
        {"name": "第一试卷网", "url": "https://www.shijuan1.com", "enabled": True},
    ],
}


def ensure_dirs():
    """确保必要目录存在"""
    for d in (DATA_DIR, DOWNLOAD_DIR, EXTRACT_DIR):
        d.mkdir(parents=True, exist_ok=True)


def load_config() -> dict:
    """加载配置，若不存在则创建默认配置"""
    ensure_dirs()
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            # 合并默认配置（保证新增字段有默认值）
            merged = {**DEFAULT_CONFIG, **cfg}
            return merged
        except Exception:
            return dict(DEFAULT_CONFIG)
    else:
        save_config(DEFAULT_CONFIG)
        return dict(DEFAULT_CONFIG)


def save_config(cfg: dict):
    """保存配置到磁盘"""
    ensure_dirs()
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
