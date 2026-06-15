"""LungMirror 历史趋势窗口 (PRD 3.7)"""

import csv
from datetime import date, timedelta

# 设置 matplotlib 中文字体（避免 CJK 字符缺失警告）
import matplotlib
matplotlib.rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei', 'DejaVu Sans']
matplotlib.rcParams['axes.unicode_minus'] = False

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure

from PyQt6.QtCore import Qt, QDate
from PyQt6.QtGui import QFont, QColor, QCursor
from PyQt6.QtWidgets import (
    QApplication,
    QDateEdit,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QFileDialog,
    QVBoxLayout,
    QWidget,
)

from database import Database


# ── 暗色主题常量 ────────────────────────────────────────────────────────────

_BG = "#1e1e2e"
_BG_CARD = "#2a2a3c"
_FG = "#e0e0e0"
_FG_DIM = "#9999aa"
_ACCENT = "#5bc96e"
_ACCENT_HOVER = "#6dd97e"
_BORDER = "#3a3a50"
_DANGER = "#e05c3a"

# matplotlib 暗色风格
_MPL_STYLE = {
    "figure.facecolor": _BG,
    "axes.facecolor": _BG_CARD,
    "axes.edgecolor": _BORDER,
    "axes.labelcolor": _FG,
    "xtick.color": _FG_DIM,
    "ytick.color": _FG_DIM,
    "grid.color": _BORDER,
    "text.color": _FG,
}


class HistoryWindow(QWidget):
    """历史趋势视图 — 健康评分 + 每日吸烟量双图表"""

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("LungMirror - 历史趋势")
        self.setMinimumSize(820, 540)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._drag_pos = None
        self._setup_ui()
        self._center_on_screen()

    # ── UI 构建 ───────────────────────────────────────────────────────────

    def _setup_ui(self):
        # 圆角容器
        self._container = QWidget(self)
        self._container.setObjectName("container")
        self._container.setStyleSheet(
            f"#container {{ background: {_BG}; border-radius: 12px; "
            f"border: 1px solid {_BORDER}; }}"
        )

        # 阴影
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 2)
        shadow.setColor(QColor(0, 0, 0, 100))
        self._container.setGraphicsEffect(shadow)

        root = QVBoxLayout(self._container)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        # ── 顶栏 ──────────────────────────────────────────────────────
        top_bar = QHBoxLayout()
        top_bar.setSpacing(12)

        title = QLabel("历史趋势")
        title.setFont(QFont("Microsoft YaHei", 14, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {_ACCENT}; border: none;")
        top_bar.addWidget(title)

        top_bar.addStretch()

        # 关闭按钮
        close_btn = QPushButton("✕")
        close_btn.setFixedSize(28, 28)
        close_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        close_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {_FG_DIM}; "
            f"border: none; font-size: 16px; }}"
            f"QPushButton:hover {{ color: {_FG}; }}"
        )
        close_btn.clicked.connect(self.close)
        top_bar.addWidget(close_btn)
        root.addLayout(top_bar)

        # ── 工具栏：日期范围 + 导出 ────────────────────────────────────
        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)

        toolbar.addWidget(self._make_label("起始日期"))
        self.start_date = QDateEdit()
        self.start_date.setCalendarPopup(True)
        self.start_date.setDisplayFormat("yyyy-MM-dd")
        self._style_date_edit(self.start_date)
        # 默认 30 天前
        self.start_date.setDate(QDate.currentDate().addDays(-30))
        toolbar.addWidget(self.start_date)

        toolbar.addWidget(self._make_label("结束日期"))
        self.end_date = QDateEdit()
        self.end_date.setCalendarPopup(True)
        self.end_date.setDisplayFormat("yyyy-MM-dd")
        self._style_date_edit(self.end_date)
        self.end_date.setDate(QDate.currentDate())
        toolbar.addWidget(self.end_date)

        refresh_btn = QPushButton("刷新")
        refresh_btn.setFont(QFont("Microsoft YaHei", 9))
        refresh_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        refresh_btn.setStyleSheet(
            f"QPushButton {{ background: {_ACCENT}; color: #111; "
            f"border: none; border-radius: 6px; padding: 5px 14px; }}"
            f"QPushButton:hover {{ background: {_ACCENT_HOVER}; }}"
        )
        refresh_btn.clicked.connect(self._refresh_chart)
        toolbar.addWidget(refresh_btn)

        toolbar.addStretch()

        export_btn = QPushButton("导出 CSV")
        export_btn.setFont(QFont("Microsoft YaHei", 9))
        export_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        export_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {_ACCENT}; "
            f"border: 1px solid {_ACCENT}; border-radius: 6px; "
            f"padding: 5px 14px; }}"
            f"QPushButton:hover {{ background: {_BG_CARD}; }}"
        )
        export_btn.clicked.connect(self._export_csv)
        toolbar.addWidget(export_btn)

        root.addLayout(toolbar)

        # ── Matplotlib 图表 ────────────────────────────────────────────
        self.figure = Figure(figsize=(8, 4.5), dpi=100)
        self.figure.subplots_adjust(hspace=0.45, left=0.10, right=0.95, top=0.94, bottom=0.10)
        self.canvas = FigureCanvas(self.figure)
        self.canvas.setStyleSheet("background: transparent;")
        root.addWidget(self.canvas, stretch=1)

        # 初始加载
        self._refresh_chart()

    # ── 工具方法 ──────────────────────────────────────────────────────────

    @staticmethod
    def _make_label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setFont(QFont("Microsoft YaHei", 9))
        lbl.setStyleSheet(f"color: {_FG_DIM}; border: none;")
        return lbl

    @staticmethod
    def _style_date_edit(de: QDateEdit):
        de.setFont(QFont("Microsoft YaHei", 9))
        de.setStyleSheet(
            f"QDateEdit {{ background: {_BG_CARD}; color: {_FG}; "
            f"border: 1px solid {_BORDER}; border-radius: 6px; "
            f"padding: 3px 6px; }}"
        )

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

    # ── 图表刷新 ──────────────────────────────────────────────────────────

    def _refresh_chart(self):
        start = self.start_date.date().toString("yyyy-MM-dd")
        end = self.end_date.date().toString("yyyy-MM-dd")
        records = self.db.get_records_range(start, end)

        self.figure.clear()

        # 设置图表背景色
        self.figure.set_facecolor(_MPL_STYLE.get("figure.facecolor", _BG))

        ax1 = self.figure.add_subplot(211)
        ax2 = self.figure.add_subplot(212)

        for ax in (ax1, ax2):
            ax.set_facecolor(_BG_CARD)
            ax.tick_params(colors=_FG_DIM, labelsize=8)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            for spine in ax.spines.values():
                spine.set_color(_BORDER)
            ax.grid(True, color=_BORDER, alpha=0.3, linewidth=0.5)

        if records:
            dates = [r["record_date"] for r in records]
            scores = [r["health_score"] for r in records]
            cigs = [r["cigarettes"] for r in records]

            # ── 上图：健康评分趋势线 ──────────────────────────────────
            ax1.plot(dates, scores, color=_ACCENT, linewidth=2, marker="o",
                     markersize=3, markerfacecolor=_ACCENT)
            ax1.fill_between(dates, scores, alpha=0.15, color=_ACCENT)
            ax1.set_ylabel("健康评分", fontsize=9, color=_FG)
            ax1.set_title("健康评分趋势", fontsize=10, color=_FG, pad=8)
            ax1.set_ylim(0, 105)

            # ── 下图：每日吸烟量柱状图 ────────────────────────────────
            bar_colors = [_DANGER if c > 0 else _ACCENT for c in cigs]
            ax2.bar(dates, cigs, color=bar_colors, alpha=0.85, width=0.8)
            ax2.set_ylabel("吸烟支数", fontsize=9, color=_FG)
            ax2.set_title("每日吸烟量", fontsize=10, color=_FG, pad=8)
            ax2.set_ylim(bottom=0)
        else:
            for ax in (ax1, ax2):
                ax.text(0.5, 0.5, "暂无数据", transform=ax.transAxes,
                        ha="center", va="center", fontsize=14, color=_FG_DIM)
            ax1.set_title("健康评分趋势", fontsize=10, color=_FG, pad=8)
            ax2.set_title("每日吸烟量", fontsize=10, color=_FG, pad=8)

        # X 轴日期标签倾斜
        for ax in (ax1, ax2):
            ax.tick_params(axis="x", rotation=30)

        self.canvas.draw()

    # ── CSV 导出 ──────────────────────────────────────────────────────────

    def _export_csv(self):
        start = self.start_date.date().toString("yyyy-MM-dd")
        end = self.end_date.date().toString("yyyy-MM-dd")
        records = self.db.get_records_range(start, end)

        if not records:
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "导出数据", "lungmirror_history.csv", "CSV Files (*.csv)"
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

    # ── 窗口大小调整 ─────────────────────────────────────────────────────

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._container.setGeometry(0, 0, self.width(), self.height())
