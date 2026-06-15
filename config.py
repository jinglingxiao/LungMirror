"""
LungMirror 配置读写模块
- 管理用户配置 (config.json)
- 统一数据目录入口
"""

import json
import os
import sys
from pathlib import Path
from typing import Any, Optional


# 应用名称
APP_NAME = "LungMirror"

# 默认配置
DEFAULT_CONFIG = {
    "setup_completed": False,
    "smoking_years": 0,
    "daily_cigarettes": 0,
    "quit_date": None,           # YYYY-MM-DD
    "initial_health_score": 0.0,
    "current_health_score": 0.0,
    "last_record_date": None,    # YYYY-MM-DD
    "autostart_enabled": False,
    "recovery_ceiling": 100,     # 修复上限
    "external_csv_path": "",     # 外部吸烟记录 CSV 路径（格式：日期,抽烟根数,备注）
    "csv_sync_time": "10:30",    # 每日自动同步时间 HH:MM
}


def get_data_dir() -> Path:
    """
    获取数据目录路径
    - 开发模式: 项目目录下的 data/
    - 生产模式 (打包后): %APPDATA%/LungMirror/
    """
    if getattr(sys, 'frozen', False):
        # PyInstaller 打包后
        base = Path(os.environ.get('APPDATA', os.path.expanduser('~')))
        data_dir = base / APP_NAME
    else:
        # 开发模式
        data_dir = Path(__file__).parent / "data"

    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_cache_dir() -> Path:
    """获取缓存目录路径"""
    if getattr(sys, 'frozen', False):
        # 打包后缓存放在 %APPDATA%/LungMirror/cache/
        base = Path(os.environ.get('APPDATA', os.path.expanduser('~')))
        cache_dir = base / APP_NAME / "cache"
    else:
        cache_dir = Path(__file__).parent / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir


def get_assets_dir() -> Path:
    """获取素材目录路径"""
    if getattr(sys, 'frozen', False):
        # 打包后素材在 exe 同目录
        return Path(sys._MEIPASS) / "assets"
    return Path(__file__).parent / "assets"


def get_config_path() -> Path:
    """获取配置文件路径"""
    return get_data_dir() / "config.json"


def load_config() -> dict:
    """
    加载配置文件
    如果不存在则返回默认配置
    """
    config_path = get_config_path()
    if config_path.exists():
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                saved = json.load(f)
            # 合并默认配置（处理新增字段）
            config = DEFAULT_CONFIG.copy()
            config.update(saved)
            return config
        except (json.JSONDecodeError, IOError):
            return DEFAULT_CONFIG.copy()
    return DEFAULT_CONFIG.copy()


def save_config(config: dict) -> None:
    """保存配置文件"""
    config_path = get_config_path()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    with open(config_path, 'w', encoding='utf-8') as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def update_config(key: str, value: Any) -> None:
    """更新单个配置项"""
    config = load_config()
    config[key] = value
    save_config(config)


def get_screen_resolution() -> tuple[int, int]:
    """
    获取主屏幕的物理分辨率（不受 DPI 缩放影响）
    返回 (width, height)

    注意：Windows 默认 DPI 缩放 (如 125%) 会导致 GetSystemMetrics
    返回逻辑分辨率而非物理分辨率。必须先调用 SetProcessDPIAware()
    才能获取真实像素尺寸，否则壁纸会被拉伸导致模糊。
    """
    try:
        import ctypes
        # 确保 DPI 感知 — 获取物理像素而非逻辑像素
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
        user32 = ctypes.windll.user32
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    except Exception:
        return 1920, 1080  # 默认 1080p


def is_first_run() -> bool:
    """判断是否为首次启动"""
    config = load_config()
    return not config.get("setup_completed", False)
