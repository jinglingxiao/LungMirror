"""LungMirror 首次运行引导对话框 (PRD 3.1)"""

from datetime import date

from PyQt6.QtCore import Qt, QDate, pyqtSignal, QTimer
from PyQt6.QtGui import QFont, QColor, QCursor
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsDropShadowEffect,
    QDateEdit,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from config import load_config, save_config
from database import Database
from health_engine import HealthEngine, calc_initial_health
from wallpaper import generate_and_set_async, get_cache_path


# ── 暗色主题常量 ────────────────────────────────────────────────────────────

_BG = "#1e1e2e"
_BG_CARD = "#2a2a3c"
_FG = "#e0e0e0"
_FG_DIM = "#9999aa"
_ACCENT = "#5bc96e"
_ACCENT_HOVER = "#6dd97e"
_BORDER = "#3a3a50"


class OnboardingDialog(QWidget):
    """设置对话框 — 首次运行不可跳过，编辑模式下可取消"""

    completed = pyqtSignal()

    def __init__(self, parent=None, editable: bool = False):
        """
        Args:
            editable: True 时显示取消按钮并允许 ESC 关闭（用于修改信息场景）
        """
        super().__init__(parent)
        self._editable = editable
        self.setWindowTitle("LungMirror - 初始设置")
        self.setFixedSize(480, 420)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._drag_pos = None
        self._setup_ui()
        self._center_on_screen()

        # 编辑模式：预填已有数据
        if editable:
            self._prefill_existing()

    # ── UI 构建 ───────────────────────────────────────────────────────────

    def _setup_ui(self):
        # 外层：圆角容器
        self._container = QWidget(self)
        self._container.setObjectName("container")
        self._container.setGeometry(0, 0, 480, 420)
        self._container.setStyleSheet(
            f"#container {{ background: {_BG}; border-radius: 16px; "
            f"border: 1px solid {_BORDER}; }}"
        )

        # 阴影
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(30)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 120))
        self._container.setGraphicsEffect(shadow)

        root = QVBoxLayout(self._container)
        root.setContentsMargins(32, 28, 32, 24)
        root.setSpacing(12)

        # 标题栏
        title_bar = QHBoxLayout()
        title_label = QLabel("LungMirror 肺镜")
        title_label.setFont(QFont("Microsoft YaHei", 18, QFont.Weight.Bold))
        title_label.setStyleSheet(f"color: {_ACCENT}; border: none;")
        title_bar.addWidget(title_label)
        title_bar.addStretch()

        # 编辑模式下显示关闭按钮
        if self._editable:
            close_btn = QPushButton("✕")
            close_btn.setFixedSize(28, 28)
            close_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            close_btn.setStyleSheet(
                f"QPushButton {{ background: transparent; color: {_FG_DIM}; "
                f"border: none; font-size: 16px; }}"
                f"QPushButton:hover {{ color: #ff6b6b; }}"
            )
            close_btn.clicked.connect(self.close)
            title_bar.addWidget(close_btn)

        root.addLayout(title_bar)

        subtitle = QLabel("了解你的肺部，从现在开始")
        subtitle.setFont(QFont("Microsoft YaHei", 10))
        subtitle.setStyleSheet(f"color: {_FG_DIM}; border: none;")
        root.addWidget(subtitle)

        root.addSpacing(8)

        # ── 烟龄 ──────────────────────────────────────────────────────
        root.addWidget(self._make_label("烟龄（年）"))
        self.years_slider, self.years_spin = self._make_slider_row(
            0, 50, 10, " 年"
        )
        root.addLayout(self._bind_slider_spin(self.years_slider, self.years_spin))

        # ── 每日平均吸烟量 ─────────────────────────────────────────────
        root.addWidget(self._make_label("每日平均吸烟量（支）"))
        self.cigs_slider, self.cigs_spin = self._make_slider_row(
            1, 80, 20, " 支"
        )
        root.addLayout(self._bind_slider_spin(self.cigs_slider, self.cigs_spin))

        # ── 开始戒烟日期 ──────────────────────────────────────────────
        root.addWidget(self._make_label("开始戒烟日期（可选）"))
        self.quit_date = QDateEdit()
        self.quit_date.setCalendarPopup(True)
        self.quit_date.setDate(QDate.currentDate())
        self.quit_date.setDisplayFormat("yyyy-MM-dd")
        self.quit_date.setFont(QFont("Microsoft YaHei", 10))
        self.quit_date.setStyleSheet(
            f"QDateEdit {{ background: {_BG_CARD}; color: {_FG}; "
            f"border: 1px solid {_BORDER}; border-radius: 6px; "
            f"padding: 4px 8px; }}"
        )
        root.addWidget(self.quit_date)

        root.addSpacing(10)

        # ── 按钮区域 ──────────────────────────────────────────────────
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(12)

        # 编辑模式下显示取消按钮
        if self._editable:
            cancel_btn = QPushButton("取消")
            cancel_btn.setFont(QFont("Microsoft YaHei", 11))
            cancel_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            cancel_btn.setStyleSheet(
                f"QPushButton {{ background: {_BG_CARD}; color: {_FG_DIM}; "
                f"border: 1px solid {_BORDER}; border-radius: 8px; padding: 10px 20px; }}"
                f"QPushButton:hover {{ background: #3a3a50; color: {_FG}; }}"
            )
            cancel_btn.clicked.connect(self.close)
            btn_layout.addWidget(cancel_btn)

        self.submit_btn = QPushButton("开始戒烟之旅" if not self._editable else "保存修改")
        self.submit_btn.setFont(QFont("Microsoft YaHei", 12, QFont.Weight.Bold))
        self.submit_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.submit_btn.setStyleSheet(
            f"QPushButton {{ background: {_ACCENT}; color: #111; "
            f"border: none; border-radius: 8px; padding: 10px; }}"
            f"QPushButton:hover {{ background: {_ACCENT_HOVER}; }}"
        )
        self.submit_btn.clicked.connect(self._on_submit)
        btn_layout.addWidget(self.submit_btn)

        root.addLayout(btn_layout)

    # ── 工具方法 ──────────────────────────────────────────────────────────

    @staticmethod
    def _make_label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setFont(QFont("Microsoft YaHei", 10))
        lbl.setStyleSheet(f"color: {_FG}; border: none;")
        return lbl

    @staticmethod
    def _make_slider_row(lo: int, hi: int, default: int, suffix: str):
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(lo, hi)
        slider.setValue(default)
        slider.setStyleSheet(
            f"QSlider::groove:horizontal {{ height: 6px; background: {_BORDER}; "
            f"border-radius: 3px; }}"
            f"QSlider::handle:horizontal {{ width: 16px; height: 16px; "
            f"margin: -5px 0; background: {_ACCENT}; border-radius: 8px; }}"
        )
        spin = QSpinBox()
        spin.setRange(lo, hi)
        spin.setValue(default)
        spin.setSuffix(suffix)
        spin.setFont(QFont("Microsoft YaHei", 10))
        spin.setStyleSheet(
            f"QSpinBox {{ background: {_BG_CARD}; color: {_FG}; "
            f"border: 1px solid {_BORDER}; border-radius: 6px; "
            f"padding: 2px 6px; min-width: 70px; }}"
        )
        return slider, spin

    @staticmethod
    def _bind_slider_spin(slider: QSlider, spin: QSpinBox) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)

        def _sync_spin(value):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)

        def _sync_slider(value):
            slider.blockSignals(True)
            slider.setValue(value)
            slider.blockSignals(False)

        slider.valueChanged.connect(_sync_spin)
        spin.valueChanged.connect(_sync_slider)

        row.addWidget(slider, stretch=1)
        row.addWidget(spin)
        return row

    # ── 居中显示 ──────────────────────────────────────────────────────────

    def _center_on_screen(self):
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            x = geo.x() + (geo.width() - self.width()) // 2
            y = geo.y() + (geo.height() - self.height()) // 2
            self.move(x, y)

    # ── 拖动窗口 ──────────────────────────────────────────────────────────

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    # ── ESC 键处理：首次运行不允许关闭，编辑模式允许 ──────────────────────

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            if self._editable:
                self.close()
            # 首次运行模式下忽略 ESC
        else:
            super().keyPressEvent(event)

    # ── 预填充已有数据 ──────────────────────────────────────────────────

    def _prefill_existing(self):
        """编辑模式下，用已保存的配置预填表单"""
        config = load_config()
        if not config.get("setup_completed"):
            return

        # 烟龄
        years = config.get("smoking_years", 10)
        self.years_slider.setValue(years)
        self.years_spin.setValue(years)

        # 每日吸烟量
        daily = config.get("daily_cigarettes", 20)
        self.cigs_slider.setValue(daily)
        self.cigs_spin.setValue(daily)

        # 戒烟日期
        quit_date_str = config.get("quit_date", "")
        if quit_date_str:
            try:
                y, m, d = map(int, quit_date_str.split("-"))
                self.quit_date.setDate(QDate(y, m, d))
            except (ValueError, TypeError):
                pass

    # ── 提交逻辑 ──────────────────────────────────────────────────────────

    def _on_submit(self):
        smoking_years = self.years_spin.value()
        daily_cigarettes = self.cigs_spin.value()
        quit_date_str = self.quit_date.date().toString("yyyy-MM-dd")

        # 1. 计算初始健康评分
        initial_score = calc_initial_health(smoking_years, daily_cigarettes)

        # 2. 保存配置
        config = load_config()
        config.update({
            "setup_completed": True,
            "smoking_years": smoking_years,
            "daily_cigarettes": daily_cigarettes,
            "quit_date": quit_date_str,
            "initial_health_score": initial_score,
            "current_health_score": initial_score,
        })
        save_config(config)

        # 3. 初始化数据库 — 插入第一条记录
        db = Database()
        today_str = date.today().isoformat()
        streak = 1 if daily_cigarettes == 0 else 0
        db.insert_record(today_str, 0, initial_score, streak)

        # 4. 生成初始壁纸
        engine = HealthEngine(db, config)
        next_milestone = engine.get_next_milestone(streak)
        days_to_milestone = max(0, next_milestone[0] - streak)

        generate_and_set_async(
            health_score=initial_score,
            streak_days=streak,
            cigarettes_avoided=0,
            next_milestone=next_milestone,
            days_to_milestone=days_to_milestone,
            cigarettes_today=0,
            cache_path=get_cache_path(),
        )

        # 5. 发射完成信号并关闭（主程序处理欢迎气泡）
        QApplication.instance().processEvents()
        self.completed.emit()
        self.close()
