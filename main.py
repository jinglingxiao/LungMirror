"""
LungMirror 肺镜 — 主程序入口
运行于 Windows 系统托盘的轻量级戒烟激励工具
"""

import sys
import os
from datetime import date, datetime

# 确保项目目录在 Python 路径中
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont

from config import load_config, save_config, update_config, is_first_run, get_cache_dir
from database import Database
from health_engine import HealthEngine, calc_initial_health
from wallpaper import generate_and_set_wallpaper, get_cache_path
from ui.tray import TrayIcon
from ui.onboarding import OnboardingDialog
from ui.daily_popup import DailyPopup
from ui.history import HistoryWindow


class LungMirrorApp:
    """LungMirror 主应用控制器"""

    def __init__(self):
        self.app = QApplication(sys.argv)
        self.app.setQuitOnLastWindowClosed(False)  # 托盘应用不因窗口关闭而退出

        # 设置全局字体
        font = QFont("Microsoft YaHei", 9)
        self.app.setFont(font)

        # 初始化核心组件
        self.db = Database()
        self.config = load_config()
        self.health_engine = HealthEngine(self.db, self.config)

        # UI 组件（延迟创建）
        self.tray = None
        self.onboarding = None
        self.daily_popup = None
        self.history_window = None

        # CSV 同步状态
        self._csv_sync_timer = None
        self._csv_last_sync_hash = None  # 防止重复同步

    def run(self):
        """启动应用"""
        # 创建系统托盘
        self.tray = TrayIcon()
        self._connect_tray_signals()

        if is_first_run():
            # 首次启动：显示引导界面
            self._show_onboarding()
        else:
            # 非首次：检测缺失日期 → 弹窗补录
            current_score = self.config.get("current_health_score", 50.0)
            self.tray.update_icon(current_score)
            self._check_daily_record()
            self._check_missing_days()

            # 每日定时检查缺失日期（每 24 小时）
            self._check_timer = QTimer()
            self._check_timer.timeout.connect(self._check_missing_days)
            self._check_timer.start(24 * 60 * 60 * 1000)

            # 启动 CSV 外部数据同步定时器
            self._setup_csv_sync_timer()

        return self.app.exec()

    def _connect_tray_signals(self):
        """连接托盘菜单信号"""
        self.tray.record_clicked.connect(self._show_daily_popup)
        self.tray.history_clicked.connect(self._show_history)
        self.tray.scale_card_clicked.connect(self._show_scale_card)
        self.tray.settings_clicked.connect(self._show_onboarding_edit)
        self.tray.backfill_clicked.connect(self._show_backfill)
        self.tray.csv_settings_clicked.connect(self._show_csv_settings)
        self.tray.export_clicked.connect(self._export_csv)
        self.tray.about_clicked.connect(self._show_about)
        self.tray.quit_clicked.connect(self._quit_app)

    def _show_onboarding(self):
        """显示首次启动引导"""
        self.onboarding = OnboardingDialog()
        self.onboarding.completed.connect(self._on_onboarding_completed)
        self.onboarding.show()

    def _on_onboarding_completed(self):
        """引导完成后的处理"""
        self.config = load_config()  # 重新加载配置
        self.health_engine = HealthEngine(self.db, self.config)

        current_score = self.config.get("current_health_score", 50.0)
        if self.tray:
            self.tray.update_icon(current_score)

        # 欢迎气泡
        if self.tray:
            self.tray.show_bubble("LungMirror 肺镜", "欢迎加入，你的戒烟旅程从今天开始！")

    def _show_onboarding_edit(self):
        """从菜单修改基本信息（可取消）"""
        self.onboarding = OnboardingDialog(editable=True)
        self.onboarding.completed.connect(self._on_onboarding_completed)
        self.onboarding.show()

    def _check_missing_days(self):
        """检测缺失日期，如果有则弹出补录对话框"""
        quit_date = self.config.get("quit_date")
        if not quit_date:
            return

        missing = self.db.get_missing_dates(quit_date)
        if not missing:
            return

        # 有缺失日期 → 弹出补录对话框（逐天补录模式）
        from ui.backfill import BackfillDialog
        dialog = BackfillDialog(
            self.db, self.config, self.health_engine,
            missing_dates=missing,
        )
        dialog.backfill_completed.connect(self._on_backfill_completed)
        dialog.exec()

    def _refresh_wallpaper(self):
        """根据当前数据刷新壁纸"""
        from health_engine import HealthEngine
        config = load_config()
        engine = HealthEngine(self.db, config)
        streak = self.db.calculate_streak(date.today().isoformat())
        avoided = self.db.get_total_cigarettes_avoided(
            daily_avg=config.get("daily_cigarettes", 0),
            quit_date=config.get("quit_date"),
        )
        next_milestone = engine.get_next_milestone(streak)
        days_to_milestone = max(0, next_milestone[0] - streak)
        current_score = config.get("current_health_score", 50.0)

        from wallpaper import generate_and_set_async, get_cache_path
        generate_and_set_async(
            health_score=current_score,
            streak_days=streak,
            cigarettes_avoided=avoided,
            next_milestone=next_milestone,
            days_to_milestone=days_to_milestone,
            cigarettes_today=0,
            cache_path=get_cache_path(),
        )

    def _show_backfill(self):
        """显示历史补录对话框（日历模式，自由选择日期）"""
        from ui.backfill import BackfillDialog
        dialog = BackfillDialog(self.db, self.config, self.health_engine, parent=None)
        dialog.backfill_completed.connect(self._on_backfill_completed)
        dialog.exec()

    def _on_backfill_completed(self):
        """补录完成后刷新壁纸和数据"""
        self.config = load_config()
        self._refresh_wallpaper()
        if self.tray:
            current_score = self.config.get("current_health_score", 50.0)
            self.tray.update_icon(current_score)

    def _check_daily_record(self):
        """检查今天是否已记录，未记录则弹出每日弹窗。
        如果已连接外部数据源（CSV），则跳过自动弹窗，由外部数据自动同步。"""
        # 外部数据源已连接 → 不自动弹窗
        csv_path = self.config.get("external_csv_path", "")
        if csv_path and csv_path.strip():
            return

        last_date = self.config.get("last_record_date")
        today = date.today().isoformat()

        if last_date != today:
            # 延迟 30 秒弹出，避免开机卡顿
            QTimer.singleShot(30000, self._show_daily_popup)

    def _show_daily_popup(self):
        """显示每日弹窗"""
        # 防止重复弹窗
        if self.daily_popup is not None and self.daily_popup.isVisible():
            self.daily_popup.raise_()
            return

        self.daily_popup = DailyPopup(self.db, self.config, self.health_engine)
        self.daily_popup.record_submitted.connect(self._on_record_submitted)
        # 设置提醒回调，使用主程序的托盘显示气泡
        self.daily_popup._remind_callback = lambda t, m: (
            self.tray.show_bubble(t, m) if self.tray else None
        )
        self.daily_popup.show_at_corner()
        self.daily_popup.show_with_delay(0)  # 手动点击时立即显示

    def _on_record_submitted(self, cigarettes_today: int):
        """每日记录提交后的处理"""
        self.config = load_config()
        current_score = self.config.get("current_health_score", 50.0)

        # 更新托盘图标
        if self.tray:
            self.tray.update_icon(current_score)

            if cigarettes_today == 0:
                self.tray.show_bubble("LungMirror 肺镜", "今天也做到了！肺正在悄悄恢复 💪")
            else:
                self.tray.show_bubble("LungMirror 肺镜", f"记录已保存，今日 {cigarettes_today} 支")

    def _show_history(self):
        """显示历史趋势窗口"""
        self.history_window = HistoryWindow(self.db)
        self.history_window.show()

    def _show_scale_card(self):
        """显示阶段比对卡"""
        from ui.daily_popup import ColorScaleDialog
        dialog = ColorScaleDialog()
        dialog.exec()

    def _export_csv(self):
        """导出 CSV 数据"""
        # 使用 tray 中已有的导出逻辑
        self.tray._on_export()

    def _show_about(self):
        """显示关于对话框"""
        QMessageBox.about(
            None,
            "关于 LungMirror 肺镜",
            "<h3>LungMirror 肺镜 v1.0</h3>"
            "<p>一款运行于 Windows 系统托盘的轻量级戒烟激励工具。</p>"
            "<p>每天打开电脑，桌面就是镜子——照出肺的真实状态。</p>"
            "<p>每戒一天，肺部图像就悄悄变好一点点。</p>"
            "<hr>"
            "<p>所有健康度算法参数均来源于权威临床研究文献。</p>"
        )

    # ── CSV 外部数据同步 ──────────────────────────────────────────────────

    def _setup_csv_sync_timer(self):
        """设置 CSV 同步定时器：每日 10:30 自动同步"""
        csv_path = self.config.get("external_csv_path", "")
        if not csv_path:
            return

        sync_time = self.config.get("csv_sync_time", "10:30")
        try:
            hour, minute = map(int, sync_time.split(":"))
        except (ValueError, AttributeError):
            hour, minute = 10, 30

        # 计算距离下次同步时间的毫秒数
        now = datetime.now()
        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now:
            # 今天的时间已过，设为明天
            from datetime import timedelta
            target += timedelta(days=1)

        delay_ms = int((target - now).total_seconds() * 1000)

        # 首次触发延迟
        self._csv_sync_timer = QTimer()
        self._csv_sync_timer.setSingleShot(True)
        self._csv_sync_timer.timeout.connect(self._on_csv_sync_first)
        self._csv_sync_timer.start(delay_ms)

    def _on_csv_sync_first(self):
        """首次 CSV 同步触发后，切换为每 24 小时定时"""
        self._sync_csv_data()
        # 切换为每 24 小时
        self._csv_sync_timer = QTimer()
        self._csv_sync_timer.timeout.connect(self._sync_csv_data)
        self._csv_sync_timer.start(24 * 60 * 60 * 1000)

    def _sync_csv_data(self):
        """执行 CSV 数据同步"""
        csv_path = self.config.get("external_csv_path", "")
        if not csv_path:
            return

        from csv_sync import sync_csv_to_db
        result = sync_csv_to_db(csv_path, self.db, self.config)

        if result["added"] > 0 or result["updated"] > 0:
            # 有数据变更，刷新壁纸
            self.config = load_config()
            self._refresh_wallpaper()
            current_score = self.config.get("current_health_score", 50.0)
            if self.tray:
                self.tray.update_icon(current_score)
                msg_parts = []
                if result["added"] > 0:
                    msg_parts.append(f"新增 {result['added']} 条")
                if result["updated"] > 0:
                    msg_parts.append(f"更新 {result['updated']} 条")
                self.tray.show_bubble("外部数据同步", "、".join(msg_parts))
        else:
            logger_msg = f"CSV 同步完成：无新增/更新（跳过 {result['skipped']} 条）"
            import logging
            logging.getLogger("LungMirror").info(logger_msg)

    def _show_csv_settings(self):
        """显示 CSV 外部数据源设置对话框"""
        from ui.csv_settings import CsvSettingsDialog
        dialog = CsvSettingsDialog(self.config)
        if dialog.exec():
            # 用户确认，重新加载配置并重启定时器
            self.config = load_config()
            if self._csv_sync_timer:
                self._csv_sync_timer.stop()
            self._setup_csv_sync_timer()
            # 立即尝试同步一次
            self._sync_csv_data()

    def _quit_app(self):
        """退出应用"""
        self.app.quit()


def main():
    """程序入口"""
    # 高 DPI 支持
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    # DPI 感知（Windows）— 确保渲染引擎和 UI 都获取物理分辨率
    try:
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

    app = LungMirrorApp()
    sys.exit(app.run())


if __name__ == "__main__":
    main()
