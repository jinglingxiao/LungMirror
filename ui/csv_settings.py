"""LungMirror 外部 CSV 数据源设置对话框"""

from PyQt6.QtCore import Qt, QTime
from PyQt6.QtGui import QFont, QColor, QCursor
from PyQt6.QtWidgets import (
    QDialog, QGraphicsDropShadowEffect,
    QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QVBoxLayout, QWidget,
    QFileDialog, QTimeEdit,
)

from config import load_config, save_config
from csv_sync import validate_csv_path


# ── 暗色主题常量 ──
_BG = "#1e1e2e"
_BG_CARD = "#2a2a3c"
_FG = "#e0e0e0"
_FG_DIM = "#9999aa"
_ACCENT = "#5bc96e"
_ACCENT_HOVER = "#6dd97e"
_DANGER = "#e05c3a"
_BORDER = "#3a3a50"


class CsvSettingsDialog(QDialog):
    """外部 CSV 数据源设置对话框"""

    def __init__(self, config: dict, parent=None):
        super().__init__(parent)
        self._config = config
        self.setWindowTitle("外部数据源设置")
        self.setFixedSize(500, 300)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._drag_pos = None
        self._setup_ui()
        self._center_on_screen()
        self._prefill()

    # ── UI 构建 ──

    def _setup_ui(self):
        self._container = QWidget(self)
        self._container.setObjectName("csv_container")
        self._container.setGeometry(0, 0, 500, 300)
        self._container.setStyleSheet(
            f"#csv_container {{ background: {_BG}; border-radius: 16px; "
            f"border: 1px solid {_BORDER}; }}"
        )

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(30)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 120))
        self._container.setGraphicsEffect(shadow)

        root = QVBoxLayout(self._container)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(14)

        # 标题栏
        title_bar = QHBoxLayout()
        title = QLabel("外部数据源设置")
        title.setFont(QFont("Microsoft YaHei", 16, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {_ACCENT}; border: none;")
        title_bar.addWidget(title)
        title_bar.addStretch()

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(28, 28)
        close_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        close_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {_FG_DIM}; "
            f"border: none; font-size: 16px; }}"
            f"QPushButton:hover {{ color: #ff6b6b; }}"
        )
        close_btn.clicked.connect(self.reject)
        title_bar.addWidget(close_btn)
        root.addLayout(title_bar)

        # 说明
        desc = QLabel("连接外部吸烟记录 CSV 文件，每日自动同步数据到 LungMirror\n"
                      "CSV 格式：日期,抽烟根数,备注")
        desc.setFont(QFont("Microsoft YaHei", 9))
        desc.setStyleSheet(f"color: {_FG_DIM}; border: none;")
        desc.setWordWrap(True)
        root.addWidget(desc)

        # CSV 路径
        root.addWidget(self._make_label("CSV 文件路径"))
        path_row = QHBoxLayout()
        path_row.setSpacing(8)

        self.path_edit = QLineEdit()
        self.path_edit.setFont(QFont("Microsoft YaHei", 9))
        self.path_edit.setPlaceholderText("选择或输入 CSV 文件路径...")
        self.path_edit.setStyleSheet(
            f"QLineEdit {{ background: {_BG_CARD}; color: {_FG}; "
            f"border: 1px solid {_BORDER}; border-radius: 6px; "
            f"padding: 6px 10px; }}"
        )
        self.path_edit.textChanged.connect(self._validate_path)
        path_row.addWidget(self.path_edit, stretch=1)

        browse_btn = QPushButton("浏览")
        browse_btn.setFont(QFont("Microsoft YaHei", 9))
        browse_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        browse_btn.setStyleSheet(
            f"QPushButton {{ background: {_BG_CARD}; color: {_FG}; "
            f"border: 1px solid {_BORDER}; border-radius: 6px; "
            f"padding: 6px 14px; }}"
            f"QPushButton:hover {{ background: #3a3a50; }}"
        )
        browse_btn.clicked.connect(self._browse_csv)
        path_row.addWidget(browse_btn)
        root.addLayout(path_row)

        # 验证状态
        self.status_label = QLabel("")
        self.status_label.setFont(QFont("Microsoft YaHei", 9))
        self.status_label.setStyleSheet(f"color: {_FG_DIM}; border: none;")
        root.addWidget(self.status_label)

        # 同步时间
        time_row = QHBoxLayout()
        time_label = QLabel("每日同步时间")
        time_label.setFont(QFont("Microsoft YaHei", 10))
        time_label.setStyleSheet(f"color: {_FG}; border: none;")
        time_row.addWidget(time_label)

        self.time_edit = QTimeEdit()
        self.time_edit.setDisplayFormat("HH:mm")
        self.time_edit.setTime(QTime(10, 30))
        self.time_edit.setFont(QFont("Microsoft YaHei", 10))
        self.time_edit.setStyleSheet(
            f"QTimeEdit {{ background: {_BG_CARD}; color: {_FG}; "
            f"border: 1px solid {_BORDER}; border-radius: 6px; "
            f"padding: 4px 8px; }}"
        )
        time_row.addWidget(self.time_edit)
        time_row.addStretch()
        root.addLayout(time_row)

        root.addSpacing(4)

        # 按钮
        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)

        cancel_btn = QPushButton("取消")
        cancel_btn.setFont(QFont("Microsoft YaHei", 11))
        cancel_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        cancel_btn.setStyleSheet(
            f"QPushButton {{ background: {_BG_CARD}; color: {_FG_DIM}; "
            f"border: 1px solid {_BORDER}; border-radius: 8px; padding: 8px 20px; }}"
            f"QPushButton:hover {{ background: #3a3a50; color: {_FG}; }}"
        )
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        save_btn = QPushButton("保存并同步")
        save_btn.setFont(QFont("Microsoft YaHei", 11, QFont.Weight.Bold))
        save_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        save_btn.setStyleSheet(
            f"QPushButton {{ background: {_ACCENT}; color: #111; "
            f"border: none; border-radius: 8px; padding: 8px 20px; }}"
            f"QPushButton:hover {{ background: {_ACCENT_HOVER}; }}"
        )
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(save_btn)

        root.addLayout(btn_row)

    # ── 工具方法 ──

    @staticmethod
    def _make_label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setFont(QFont("Microsoft YaHei", 10))
        lbl.setStyleSheet(f"color: {_FG}; border: none;")
        return lbl

    def _center_on_screen(self):
        from PyQt6.QtWidgets import QApplication
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            x = geo.x() + (geo.width() - self.width()) // 2
            y = geo.y() + (geo.height() - self.height()) // 2
            self.move(x, y)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
        else:
            super().keyPressEvent(event)

    # ── 业务逻辑 ──

    def _prefill(self):
        """用已有配置预填"""
        csv_path = self._config.get("external_csv_path", "")
        if csv_path:
            self.path_edit.setText(csv_path)

        sync_time = self._config.get("csv_sync_time", "10:30")
        try:
            parts = sync_time.split(":")
            self.time_edit.setTime(QTime(int(parts[0]), int(parts[1])))
        except (ValueError, IndexError):
            pass

    def _browse_csv(self):
        """浏览选择 CSV 文件"""
        path, _ = QFileDialog.getOpenFileName(
            self, "选择吸烟记录 CSV", "",
            "CSV 文件 (*.csv);;所有文件 (*.*)"
        )
        if path:
            self.path_edit.setText(path)

    def _validate_path(self, path: str):
        """实时验证路径"""
        if not path:
            self.status_label.setText("")
            self.status_label.setStyleSheet(f"color: {_FG_DIM}; border: none;")
            return

        is_valid, message = validate_csv_path(path)
        if is_valid:
            self.status_label.setText(f"✓ {message}")
            self.status_label.setStyleSheet(f"color: {_ACCENT}; border: none;")
        else:
            self.status_label.setText(f"✗ {message}")
            self.status_label.setStyleSheet(f"color: {_DANGER}; border: none;")

    def _on_save(self):
        """保存设置"""
        csv_path = self.path_edit.text().strip()
        sync_time = self.time_edit.time().toString("HH:mm")

        # 如果路径非空，验证
        if csv_path:
            is_valid, message = validate_csv_path(csv_path)
            if not is_valid:
                self.status_label.setText(f"✗ {message}")
                self.status_label.setStyleSheet(f"color: {_DANGER}; border: none;")
                return

        # 保存到配置
        config = load_config()
        config["external_csv_path"] = csv_path
        config["csv_sync_time"] = sync_time
        save_config(config)

        self.accept()
