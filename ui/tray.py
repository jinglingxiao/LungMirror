"""System tray icon and menu for LungMirror."""

import csv
import io
import os
import sys
import winreg

from PIL import Image, ImageDraw
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import QApplication, QFileDialog, QMenu, QSystemTrayIcon

APP_NAME = "LungMirror"

# ---------------------------------------------------------------------------
# Auto-start command: 开机自启注册表命令
# - EXE 模式: 直接运行打包后的 EXE（已内置 console=False）
# - 开发模式: 用 pythonw.exe 无控制台运行 main.py
# ---------------------------------------------------------------------------
if getattr(sys, 'frozen', False):
    # 打包模式：EXE 自身路径（PyInstaller --noconsole 已隐藏控制台）
    _exe_path = sys.executable
    APP_PATH = f'"{_exe_path}"'
else:
    # 开发模式：pythonw.exe 不会弹控制台窗口
    _script_dir = os.path.dirname(os.path.abspath(__file__))
    _main_py = os.path.normpath(os.path.join(_script_dir, '..', 'main.py'))
    _python_dir = os.path.dirname(sys.executable)
    _pythonw = os.path.join(_python_dir, 'pythonw.exe')
    if not os.path.isfile(_pythonw):
        _pythonw = sys.executable  # fallback（会弹控制台，但至少能运行）
    APP_PATH = f'"{_pythonw}" "{_main_py}"'

_AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


# ---------------------------------------------------------------------------
# Auto-start registry helpers
# ---------------------------------------------------------------------------

def set_autostart(enabled: bool):
    """Enable or disable auto-start via Windows registry."""
    key = winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        _AUTOSTART_KEY,
        0,
        winreg.KEY_SET_VALUE,
    )
    if enabled:
        winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, APP_PATH)
    else:
        try:
            winreg.DeleteValue(key, APP_NAME)
        except FileNotFoundError:
            pass
    winreg.CloseKey(key)


def is_autostart_enabled() -> bool:
    """Check if auto-start is currently enabled."""
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            _AUTOSTART_KEY,
            0,
            winreg.KEY_READ,
        )
        value, _ = winreg.QueryValueEx(key, APP_NAME)
        winreg.CloseKey(key)
        return True
    except FileNotFoundError:
        return False


# ---------------------------------------------------------------------------
# Dynamic icon generation
# ---------------------------------------------------------------------------

def _generate_icon_image(health_score: float, size: int) -> Image.Image:
    """Generate a simplified lung icon at given size."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Interpolate color: red (#e05c3a) at 0 -> green (#5bc96e) at 100
    t = max(0.0, min(1.0, health_score / 100.0))
    r = int(224 * (1 - t) + 91 * t)
    g = int(92 * (1 - t) + 201 * t)
    b = int(58 * (1 - t) + 110 * t)
    color = (r, g, b, 255)

    # Draw simplified lung shape (two oval lobes)
    margin = max(1, size // 8)
    # Left lobe
    draw.ellipse([margin, margin, size // 2 - 1, size - margin], fill=color)
    # Right lobe
    draw.ellipse([size // 2 + 1, margin, size - margin, size - margin], fill=color)
    # Trachea (small rectangle at top center)
    tw = max(1, size // 6)
    draw.rectangle([size // 2 - tw, 0, size // 2 + tw, margin + 2], fill=color)

    return img


def _pil_to_qpixmap(pil_img: Image.Image) -> QPixmap:
    """Convert a Pillow image to QPixmap."""
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG")
    buf.seek(0)
    qpm = QPixmap()
    qpm.loadFromData(buf.getvalue())
    return qpm


def generate_tray_icon(health_score: float) -> QIcon:
    """Generate QIcon for system tray with multi-resolution support."""
    img16 = _generate_icon_image(health_score, 16)
    img32 = _generate_icon_image(health_score, 32)

    icon = QIcon()
    icon.addPixmap(_pil_to_qpixmap(img16))
    icon.addPixmap(_pil_to_qpixmap(img32))
    return icon


# ---------------------------------------------------------------------------
# TrayIcon class
# ---------------------------------------------------------------------------

class TrayIcon(QObject):
    """System tray icon manager."""

    record_clicked = pyqtSignal()       # 今日记录
    history_clicked = pyqtSignal()      # 查看历史趋势
    scale_card_clicked = pyqtSignal()   # 阶段比对卡
    settings_clicked = pyqtSignal()      # 修改基本信息
    backfill_clicked = pyqtSignal()      # 历史吸烟补录
    csv_settings_clicked = pyqtSignal()  # 外部数据源设置
    export_clicked = pyqtSignal()       # 导出数据 (CSV)
    about_clicked = pyqtSignal()        # 关于 LungMirror
    quit_clicked = pyqtSignal()         # 退出

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tray = QSystemTrayIcon()
        self._autostart_action = None
        # 先设置默认图标，再创建菜单并显示
        self.update_icon(50)
        self._setup_menu()

    def _setup_menu(self):
        """Build right-click menu."""
        menu = QMenu()

        actions = [
            ("今日记录", self.record_clicked.emit),
            ("---", None),
            ("\u25c6 阶段比对卡", self.scale_card_clicked.emit),
            ("查看历史趋势", self.history_clicked.emit),
            ("历史吸烟补录", self.backfill_clicked.emit),
            ("外部数据源", self.csv_settings_clicked.emit),
            ("修改基本信息", self.settings_clicked.emit),
            ("导出数据 (CSV)", self._on_export),
            ("---", None),
            ("开机自启", self._toggle_autostart),   # checkable
            ("关于 LungMirror", self.about_clicked.emit),
            ("---", None),
            ("退出", self.quit_clicked.emit),
        ]

        for label, callback in actions:
            if label == "---":
                menu.addSeparator()
            elif label == "开机自启":
                action = menu.addAction(label)
                action.setCheckable(True)
                action.setChecked(is_autostart_enabled())
                action.triggered.connect(callback)
                self._autostart_action = action
            else:
                action = menu.addAction(label)
                action.triggered.connect(callback)

        self.tray.setContextMenu(menu)
        self.tray.show()

    # -- Menu callbacks --

    def _toggle_autostart(self, checked: bool):
        """Handle auto-start toggle."""
        set_autostart(checked)

    def _on_export(self):
        """Export all daily records to CSV file."""
        from database import Database

        db = Database()
        records = db.get_all_records()

        path, _ = QFileDialog.getSaveFileName(
            None, "导出数据", "lungmirror_data.csv", "CSV Files (*.csv)"
        )
        if not path:
            return

        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["日期", "吸烟支数", "健康度", "连续戒烟天数"])
            for r in records:
                writer.writerow([
                    r["record_date"],
                    r["cigarettes"],
                    round(r["health_score"], 4),
                    r["streak_days"],
                ])

        self.show_bubble("导出成功", f"数据已保存到 {path}")

    # -- Public API --

    def update_icon(self, health_score: float):
        """Generate and set tray icon based on health score."""
        icon = generate_tray_icon(health_score)
        self.tray.setIcon(icon)

    def show_bubble(self, title: str, message: str):
        """Show balloon notification from tray."""
        self.tray.showMessage(
            title,
            message,
            QSystemTrayIcon.MessageIcon.Information,
            3000,
        )
