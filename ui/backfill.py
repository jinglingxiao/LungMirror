"""LungMirror 历史吸烟补录对话框 — 手动补录缺失日期的数据"""

from datetime import date, timedelta

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QColor
from PyQt6.QtWidgets import (
    QCalendarWidget, QDialog, QHBoxLayout, QLabel,
    QPushButton, QSpinBox, QVBoxLayout, QWidget,
    QGraphicsDropShadowEffect, QScrollArea, QFrame,
)

from config import load_config
from database import Database
from health_engine import HealthEngine


# ── 暗色主题 ──
_BG = "#1e1e2e"
_BG_CARD = "#2a2a3c"
_FG = "#e0e0e0"
_FG_DIM = "#9999aa"
_ACCENT = "#5bc96e"
_ACCENT_HOVER = "#6dd97e"
_BORDER = "#3a3a50"
_DANGER = "#e05c3a"
_WARN = "#f0c040"


class BackfillDialog(QDialog):
    """历史吸烟补录对话框 — 支持两种模式：

    1. 日历模式（默认）：自由选择日期补录
    2. 缺失日期模式：从 get_missing_dates() 获取缺失日期列表，
       逐天让用户确认吸烟数量
    """

    backfill_completed = pyqtSignal()

    def __init__(self, db: Database, config: dict,
                 health_engine: HealthEngine,
                 missing_dates: list[str] = None,
                 parent=None):
        super().__init__(parent)
        self._db = db
        self._config = config
        self._health_engine = health_engine
        self._missing_dates = missing_dates or []
        self._current_idx = 0
        self._drag_pos = None

        if self._missing_dates:
            # 缺失日期逐天补录模式
            self.setWindowTitle("补录缺失日期")
            self.setFixedSize(400, 340)
            self._setup_missing_ui()
        else:
            # 自由日历模式
            self.setWindowTitle("历史补录")
            self.setFixedSize(420, 480)
            self._setup_calendar_ui()

        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    # ═══════════════════════════════════════════════════════════════
    # 模式1：缺失日期逐天补录
    # ═══════════════════════════════════════════════════════════════

    def _setup_missing_ui(self):
        container = QWidget(self)
        container.setObjectName("bf_container")
        container.setGeometry(0, 0, 400, 340)
        container.setStyleSheet(
            f"#bf_container {{ background: {_BG}; border-radius: 12px; "
            f"border: 1px solid {_BORDER}; }}"
        )

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(20)
        shadow.setOffset(0, 2)
        shadow.setColor(QColor(_BG_CARD))
        container.setGraphicsEffect(shadow)

        root = QVBoxLayout(container)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        # ── 顶栏 ──
        top_bar = QHBoxLayout()
        title = QLabel("补录缺失日期")
        title.setFont(QFont("Microsoft YaHei", 14, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {_WARN}; border: none;")
        top_bar.addWidget(title)
        top_bar.addStretch()

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(24, 24)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {_FG_DIM}; "
            f"border: none; font-size: 14px; }}"
            f"QPushButton:hover {{ color: {_FG}; }}"
        )
        close_btn.clicked.connect(self.reject)
        top_bar.addWidget(close_btn)
        root.addLayout(top_bar)

        # ── 提示 ──
        total = len(self._missing_dates)
        self.hint_label = QLabel(f"检测到 {total} 天缺失记录，请逐天补录：")
        self.hint_label.setFont(QFont("Microsoft YaHei", 10))
        self.hint_label.setStyleSheet(f"color: {_FG_DIM}; border: none;")
        self.hint_label.setWordWrap(True)
        root.addWidget(self.hint_label)

        # ── 进度 ──
        self.progress_label = QLabel("")
        self.progress_label.setFont(QFont("Microsoft YaHei", 9))
        self.progress_label.setStyleSheet(f"color: {_FG_DIM}; border: none;")
        root.addWidget(self.progress_label)

        # ── 日期显示 ──
        self.date_label = QLabel("")
        self.date_label.setFont(QFont("Microsoft YaHei", 18, QFont.Weight.Bold))
        self.date_label.setStyleSheet(f"color: {_FG}; border: none;")
        self.date_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.date_label)

        # ── 星期 ──
        self.weekday_label = QLabel("")
        self.weekday_label.setFont(QFont("Microsoft YaHei", 10))
        self.weekday_label.setStyleSheet(f"color: {_FG_DIM}; border: none;")
        self.weekday_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.weekday_label)

        # ── 数量输入 ──
        input_row = QHBoxLayout()
        input_row.setSpacing(8)
        input_row.addStretch()

        cigs_label = QLabel("吸烟")
        cigs_label.setFont(QFont("Microsoft YaHei", 11))
        cigs_label.setStyleSheet(f"color: {_FG}; border: none;")
        input_row.addWidget(cigs_label)

        self.cigs_spin = QSpinBox()
        self.cigs_spin.setRange(0, 200)
        self.cigs_spin.setValue(0)
        self.cigs_spin.setFont(QFont("Microsoft YaHei", 16, QFont.Weight.Bold))
        self.cigs_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cigs_spin.setStyleSheet(
            f"QSpinBox {{ background: {_BG_CARD}; color: {_FG}; "
            f"border: 1px solid {_BORDER}; border-radius: 6px; "
            f"padding: 4px; min-width: 80px; }}"
        )
        input_row.addWidget(self.cigs_spin)

        unit = QLabel("支")
        unit.setFont(QFont("Microsoft YaHei", 12))
        unit.setStyleSheet(f"color: {_FG_DIM}; border: none;")
        input_row.addWidget(unit)
        input_row.addStretch()
        root.addLayout(input_row)

        # ── 按钮行 ──
        btn_row = QHBoxLayout()

        skip_btn = QPushButton("跳过")
        skip_btn.setFont(QFont("Microsoft YaHei", 10))
        skip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        skip_btn.setStyleSheet(
            f"QPushButton {{ background: {_BG_CARD}; color: {_FG_DIM}; "
            f"border: 1px solid {_BORDER}; border-radius: 8px; padding: 8px 16px; }}"
            f"QPushButton:hover {{ background: {_BORDER}; }}"
        )
        skip_btn.clicked.connect(self._on_skip)
        btn_row.addWidget(skip_btn)

        btn_row.addStretch()

        self.save_btn = QPushButton("保存并继续")
        self.save_btn.setFont(QFont("Microsoft YaHei", 11, QFont.Weight.Bold))
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.setStyleSheet(
            f"QPushButton {{ background: {_ACCENT}; color: #111; "
            f"border: none; border-radius: 8px; padding: 8px 24px; }}"
            f"QPushButton:hover {{ background: {_ACCENT_HOVER}; }}"
        )
        self.save_btn.clicked.connect(self._on_save_missing)
        btn_row.addWidget(self.save_btn)
        root.addLayout(btn_row)

        # 初始显示
        self._show_current_missing()

    def _show_current_missing(self):
        """显示当前缺失日期"""
        if self._current_idx >= len(self._missing_dates):
            # 全部完成
            self._on_all_done()
            return

        ds = self._missing_dates[self._current_idx]
        total = len(self._missing_dates)
        self.progress_label.setText(f"第 {self._current_idx + 1} / {total} 天")

        # 格式化日期
        try:
            dt = date.fromisoformat(ds)
            weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
            self.date_label.setText(f"{dt.month}月{dt.day}日")
            self.weekday_label.setText(weekdays[dt.weekday()])
        except Exception:
            self.date_label.setText(ds)
            self.weekday_label.setText("")

        self.cigs_spin.setValue(0)
        self.cigs_spin.setFocus()

    def _on_save_missing(self):
        """保存当前缺失日期的记录"""
        if self._current_idx >= len(self._missing_dates):
            return

        ds = self._missing_dates[self._current_idx]
        cigarettes = self.cigs_spin.value()

        self._save_one_record(ds, cigarettes)

        self._current_idx += 1
        self._show_current_missing()

    def _on_skip(self):
        """跳过当前日期（按0支处理）"""
        if self._current_idx >= len(self._missing_dates):
            return

        ds = self._missing_dates[self._current_idx]
        self._save_one_record(ds, 0)  # 跳过=默认没抽

        self._current_idx += 1
        self._show_current_missing()

    def _on_all_done(self):
        """所有缺失日期已补录"""
        self.hint_label.setText("✓ 所有缺失日期已补录完成！")
        self.date_label.setText("完成")
        self.weekday_label.setText("")
        self.progress_label.setText("")
        self.cigs_spin.setEnabled(False)
        self.save_btn.setText("关闭")
        self.save_btn.clicked.disconnect()
        self.save_btn.clicked.connect(self.accept)
        self.backfill_completed.emit()

    # ═══════════════════════════════════════════════════════════════
    # 模式2：自由日历补录
    # ═══════════════════════════════════════════════════════════════

    def _setup_calendar_ui(self):
        container = QWidget(self)
        container.setObjectName("bf_container")
        container.setGeometry(0, 0, 420, 480)
        container.setStyleSheet(
            f"#bf_container {{ background: {_BG}; border-radius: 12px; "
            f"border: 1px solid {_BORDER}; }}"
        )

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(20)
        shadow.setOffset(0, 2)
        shadow.setColor(QColor(_BG_CARD))
        container.setGraphicsEffect(shadow)

        root = QVBoxLayout(container)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        # ── 顶栏 ──
        top_bar = QHBoxLayout()
        title = QLabel("历史吸烟补录")
        title.setFont(QFont("Microsoft YaHei", 14, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {_ACCENT}; border: none;")
        top_bar.addWidget(title)
        top_bar.addStretch()

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(24, 24)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {_FG_DIM}; "
            f"border: none; font-size: 14px; }}"
            f"QPushButton:hover {{ color: {_FG}; }}"
        )
        close_btn.clicked.connect(self.reject)
        top_bar.addWidget(close_btn)
        root.addLayout(top_bar)

        # ── 说明 ──
        hint = QLabel("选择日期并补录那天的吸烟数量（0=没抽）")
        hint.setFont(QFont("Microsoft YaHei", 9))
        hint.setStyleSheet(f"color: {_FG_DIM}; border: none;")
        hint.setWordWrap(True)
        root.addWidget(hint)

        # ── 日历 ──
        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(True)
        quit_date_str = self._config.get("quit_date")
        if quit_date_str:
            quit_dt = date.fromisoformat(quit_date_str)
            self.calendar.setMinimumDate(quit_dt)
        self.calendar.setMaximumDate(date.today())
        self.calendar.setStyleSheet(f"""
            QCalendarWidget {{
                background: {_BG_CARD};
                color: {_FG};
                border: 1px solid {_BORDER};
                border-radius: 8px;
            }}
            QCalendarWidget QToolButton {{
                color: {_FG};
                background: {_BG_CARD};
                border: none;
                padding: 4px;
            }}
            QCalendarWidget QMenu {{
                background: {_BG_CARD};
                color: {_FG};
            }}
            QCalendarWidget QAbstractItemView {{
                background: {_BG_CARD};
                color: {_FG};
                selection-background-color: {_ACCENT};
                selection-color: #111;
            }}
            QCalendarWidget QWidget#qt_calendar_navigationbar {{
                background: {_BG_CARD};
            }}
        """)
        root.addWidget(self.calendar)

        # ── 数量输入 ──
        input_row = QHBoxLayout()
        input_row.setSpacing(8)

        label = QLabel("当日吸烟")
        label.setFont(QFont("Microsoft YaHei", 10))
        label.setStyleSheet(f"color: {_FG}; border: none;")
        input_row.addWidget(label)

        self.cigs_spin_cal = QSpinBox()
        self.cigs_spin_cal.setRange(0, 200)
        self.cigs_spin_cal.setValue(0)
        self.cigs_spin_cal.setFont(QFont("Microsoft YaHei", 14, QFont.Weight.Bold))
        self.cigs_spin_cal.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cigs_spin_cal.setStyleSheet(
            f"QSpinBox {{ background: {_BG_CARD}; color: {_FG}; "
            f"border: 1px solid {_BORDER}; border-radius: 6px; "
            f"padding: 4px; min-width: 80px; }}"
        )
        input_row.addWidget(self.cigs_spin_cal)

        unit = QLabel("支")
        unit.setFont(QFont("Microsoft YaHei", 11))
        unit.setStyleSheet(f"color: {_FG_DIM}; border: none;")
        input_row.addWidget(unit)
        input_row.addStretch()
        root.addLayout(input_row)

        # ── 已有记录提示 ──
        self.record_hint = QLabel("")
        self.record_hint.setFont(QFont("Microsoft YaHei", 9))
        self.record_hint.setStyleSheet(f"color: {_FG_DIM}; border: none;")
        root.addWidget(self.record_hint)

        self.calendar.selectionChanged.connect(self._on_date_changed)
        self._on_date_changed()

        # ── 按钮行 ──
        btn_row = QHBoxLayout()
        btn_row.addStretch()

        self.save_btn_cal = QPushButton("保存补录")
        self.save_btn_cal.setFont(QFont("Microsoft YaHei", 11, QFont.Weight.Bold))
        self.save_btn_cal.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn_cal.setStyleSheet(
            f"QPushButton {{ background: {_ACCENT}; color: #111; "
            f"border: none; border-radius: 8px; padding: 8px 24px; }}"
            f"QPushButton:hover {{ background: {_ACCENT_HOVER}; }}"
        )
        self.save_btn_cal.clicked.connect(self._on_save_calendar)
        btn_row.addWidget(self.save_btn_cal)
        root.addLayout(btn_row)

    def _on_date_changed(self):
        """日历选择变化时，显示该天已有记录"""
        selected = self.calendar.selectedDate().toString("yyyy-MM-dd")
        record = self._db.get_record(selected)
        if record:
            cigs = record["cigarettes"]
            self.record_hint.setText(f"已有记录：{cigs} 支（保存将覆盖）")
            self.cigs_spin_cal.setValue(cigs)
        else:
            self.record_hint.setText("该天无记录（将新增）")
            self.cigs_spin_cal.setValue(0)

    def _on_save_calendar(self):
        """日历模式保存补录"""
        selected = self.calendar.selectedDate().toString("yyyy-MM-dd")
        cigarettes = self.cigs_spin_cal.value()
        self._save_one_record(selected, cigarettes)
        self.record_hint.setText("✓ 已保存")
        self.backfill_completed.emit()

    # ═══════════════════════════════════════════════════════════════
    # 共用逻辑
    # ═══════════════════════════════════════════════════════════════

    def _save_one_record(self, record_date: str, cigarettes: int):
        """保存单条补录记录"""
        config = load_config()
        current_score = config.get("current_health_score", 50.0)

        if cigarettes > 0:
            day_score = max(0, current_score + cigarettes * 0.042 - 0.8)
        else:
            day_score = current_score

        streak = self._db.calculate_streak(record_date)
        if cigarettes == 0:
            streak += 1

        self._db.upsert_record(record_date, cigarettes, day_score, streak)

    # ── 拖动 ──

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
