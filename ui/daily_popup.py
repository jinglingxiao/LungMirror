"""LungMirror 每日吸烟记录弹窗 (PRD 3.2)"""

from datetime import date

from PyQt6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve, pyqtSignal, QPoint
from PyQt6.QtGui import QFont, QColor, QCursor
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from config import load_config, save_config, update_config
from database import Database
from health_engine import HealthEngine
from wallpaper import generate_and_set_async, get_cache_path


# ── 暗色主题常量 ────────────────────────────────────────────────────────────

_BG = "#1e1e2e"
_BG_CARD = "#2a2a3c"
_FG = "#e0e0e0"
_FG_DIM = "#9999aa"
_ACCENT = "#5bc96e"
_ACCENT_HOVER = "#6dd97e"
_BORDER = "#3a3a50"
_REWARD = "#f0c040"


class DailyPopup(QWidget):
    """每日吸烟记录弹窗 — 右下角滑入，不抢焦点"""

    record_submitted = pyqtSignal(int)  # cigarettes_today

    _MAX_REMIND = 3
    _REMIND_INTERVAL_MS = 2 * 60 * 60 * 1000  # 2 小时

    def __init__(self, db=None, config=None, health_engine=None, parent=None):
        super().__init__(parent)
        self._db = db
        self._config = config
        self._health_engine = health_engine
        self.setWindowTitle("LungMirror - 每日记录")
        self.setFixedSize(320, 220)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self._remind_count = 0
        self._remind_timer = QTimer(self)
        self._remind_timer.setSingleShot(False)
        self._remind_timer.timeout.connect(self._on_remind)

        self._drag_pos = None
        self._setup_ui()

    # ── UI 构建 ───────────────────────────────────────────────────────────

    def _setup_ui(self):
        # 圆角容器
        self._container = QWidget(self)
        self._container.setObjectName("container")
        self._container.setGeometry(0, 0, 320, 220)
        self._container.setStyleSheet(
            f"#container {{ background: {_BG}; border-radius: 12px; "
            f"border: 1px solid {_BORDER}; }}"
        )

        # 阴影
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(20)
        shadow.setOffset(0, 2)
        shadow.setColor(QColor(0, 0, 0, 100))
        self._container.setGraphicsEffect(shadow)

        root = QVBoxLayout(self._container)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        # ── 顶栏：标题 + 关闭按钮 ──────────────────────────────────────
        top_bar = QHBoxLayout()
        top_bar.setSpacing(0)

        title = QLabel("每日记录")
        title.setFont(QFont("Microsoft YaHei", 12, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {_ACCENT}; border: none;")
        top_bar.addWidget(title)
        top_bar.addStretch()

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(24, 24)
        close_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        close_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {_FG_DIM}; "
            f"border: none; font-size: 14px; }}"
            f"QPushButton:hover {{ color: {_FG}; }}"
        )
        close_btn.clicked.connect(self._on_close)
        top_bar.addWidget(close_btn)
        root.addLayout(top_bar)

        # ── 日期 + 提示 ──────────────────────────────────────────────
        today_str = date.today().strftime("%Y年%m月%d日")
        date_label = QLabel(f"今天是 {today_str}")
        date_label.setFont(QFont("Microsoft YaHei", 9))
        date_label.setStyleSheet(f"color: {_FG_DIM}; border: none;")
        root.addWidget(date_label)

        prompt = QLabel("你今天抽了多少根烟？")
        prompt.setFont(QFont("Microsoft YaHei", 10))
        prompt.setStyleSheet(f"color: {_FG}; border: none;")
        root.addWidget(prompt)

        # ── 数量输入行 ────────────────────────────────────────────────
        input_row = QHBoxLayout()
        input_row.setSpacing(8)

        self.cigs_spin = QSpinBox()
        self.cigs_spin.setRange(0, 200)
        self.cigs_spin.setValue(0)
        self.cigs_spin.setFont(QFont("Microsoft YaHei", 14, QFont.Weight.Bold))
        self.cigs_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cigs_spin.setStyleSheet(
            f"QSpinBox {{ background: {_BG_CARD}; color: {_FG}; "
            f"border: 1px solid {_BORDER}; border-radius: 6px; "
            f"padding: 4px; min-width: 80px; }}"
        )
        input_row.addWidget(self.cigs_spin)

        unit = QLabel("支")
        unit.setFont(QFont("Microsoft YaHei", 11))
        unit.setStyleSheet(f"color: {_FG_DIM}; border: none;")
        input_row.addWidget(unit)
        input_row.addStretch()
        root.addLayout(input_row)

        # ── 昨日戒烟鼓励 ─────────────────────────────────────────────
        self.streak_label = QLabel("")
        self.streak_label.setFont(QFont("Microsoft YaHei", 9))
        self.streak_label.setStyleSheet(f"color: {_REWARD}; border: none;")
        root.addWidget(self.streak_label)
        self._update_streak_label()

        # ── 提交按钮 ─────────────────────────────────────────────────
        self.submit_btn = QPushButton("提交记录")
        self.submit_btn.setFont(QFont("Microsoft YaHei", 11, QFont.Weight.Bold))
        self.submit_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.submit_btn.setStyleSheet(
            f"QPushButton {{ background: {_ACCENT}; color: #111; "
            f"border: none; border-radius: 8px; padding: 8px; }}"
            f"QPushButton:hover {{ background: {_ACCENT_HOVER}; }}"
        )
        self.submit_btn.clicked.connect(self._on_submit)
        root.addWidget(self.submit_btn, alignment=Qt.AlignmentFlag.AlignRight)

    # ── 昨日鼓励 ──────────────────────────────────────────────────────────

    def _update_streak_label(self):
        try:
            db = self._db or Database()
            yesterday = date.today().isoformat()
            streak = db.calculate_streak(yesterday)
            if streak > 0:
                self.streak_label.setText(f"昨天也戒了！已连续 {streak} 天零吸烟")
        except Exception:
            pass

    # ── 显示与动画 ────────────────────────────────────────────────────────

    def show_at_corner(self):
        """定位到屏幕右下角，距任务栏 20px"""
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            x = geo.x() + geo.width() - self.width() - 20
            y = geo.y() + geo.height() - self.height() - 20
            self.move(x, y)

    def _show_animated(self):
        """从右下角滑入，0.3s ease-out"""
        self.show_at_corner()
        self.show()

        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            end_x = geo.x() + geo.width() - self.width() - 20
            end_y = geo.y() + geo.height() - self.height() - 20
            start_x = end_x + 60
            start_y = end_y + 60

            self.move(start_x, start_y)

            self._anim = QPropertyAnimation(self, b"pos")
            self._anim.setDuration(300)
            self._anim.setStartValue(QPoint(start_x, start_y))
            self._anim.setEndValue(QPoint(end_x, end_y))
            self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._anim.start()

    def show_with_delay(self, delay_ms: int = 30000):
        """延迟显示（默认 30 秒，避免开机卡顿）"""
        QTimer.singleShot(delay_ms, self._show_animated)

    # ── 提醒机制 ──────────────────────────────────────────────────────────

    def schedule_reminder(self):
        """启动 2 小时提醒循环，最多 _MAX_REMIND 次"""
        self._remind_count = 0
        self._remind_timer.start(self._REMIND_INTERVAL_MS)

    _remind_callback = None  # 类变量，由主程序设置气泡提醒回调

    def _on_remind(self):
        if self._remind_count >= self._MAX_REMIND:
            self._remind_timer.stop()
            return
        self._remind_count += 1
        # 通过回调通知主程序显示气泡，避免重复创建 TrayIcon
        if self._remind_callback:
            self._remind_callback("LungMirror", "别忘了记录今天的吸烟情况哦！")

    def _stop_reminder(self):
        self._remind_timer.stop()

    # ── 拖动 ──────────────────────────────────────────────────────────────

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    # ── 关闭（不提交） ────────────────────────────────────────────────────

    def _on_close(self):
        self.hide()
        self.schedule_reminder()

    # ── 提交逻辑 ──────────────────────────────────────────────────────────

    def _on_submit(self):
        cigarettes = self.cigs_spin.value()
        today_str = date.today().isoformat()

        # 1. 重算健康评分
        config = self._config or load_config()
        db = self._db or Database()
        engine = self._health_engine or HealthEngine(db, config)
        new_score = engine.recalculate(cigarettes)

        # 2. 计算连续天数
        streak = db.calculate_streak(today_str)
        if cigarettes == 0:
            streak += 1

        # 3. 插入数据库记录
        db.insert_record(today_str, cigarettes, new_score, streak)

        # 4. 更新配置
        config["current_health_score"] = new_score
        config["last_record_date"] = today_str
        save_config(config)

        # 5. 生成并设置壁纸
        next_milestone = engine.get_next_milestone(streak)
        days_to_milestone = max(0, next_milestone[0] - streak)
        avoided = db.get_total_cigarettes_avoided(
            daily_avg=config.get("daily_cigarettes", 0),
            quit_date=config.get("quit_date"),
        )

        generate_and_set_async(
            health_score=new_score,
            streak_days=streak,
            cigarettes_avoided=avoided,
            next_milestone=next_milestone,
            days_to_milestone=days_to_milestone,
            cigarettes_today=cigarettes,
            cache_path=get_cache_path(),
        )

        # 6. 停止提醒 & 发射信号（主程序会处理气泡通知）
        self._stop_reminder()
        self.record_submitted.emit(cigarettes)
        self.hide()

    # ── 重新显示（用于手动触发） ──────────────────────────────────────────

    def reset_and_show(self):
        """重置表单并显示"""
        self.cigs_spin.setValue(0)
        self._update_streak_label()
        self._show_animated()
