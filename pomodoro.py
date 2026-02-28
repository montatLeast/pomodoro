import sys
from pathlib import Path

from PyQt6.QtCore import QTimer, Qt, QSize
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QStyle,
    QWidget,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QHBoxLayout,
)

STUDY_SECONDS = 45 * 60  # 学习 45 分钟
BREAK_SECONDS = 10 * 60  # 休息 10 分钟

ICON_NAME = "icons8-tomato-16.ico"


def _get_icon_path() -> Path | None:
    """返回图标路径，支持本地运行与 PyInstaller 打包后的 exe。"""
    if getattr(sys, "frozen", False):
        base = Path(sys._MEIPASS)
    else:
        base = Path(__file__).resolve().parent
    path = base / "icons" / ICON_NAME
    return path if path.exists() else None


class PomodoroWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()

        self.study_seconds = STUDY_SECONDS
        self.break_seconds = BREAK_SECONDS
        self.current_phase = "study"  # "study" 或 "break"

        self.remaining_seconds = self.study_seconds
        self.is_running = False

        self._init_ui()
        self._init_timer()

    def _init_ui(self) -> None:
        self.setWindowTitle("番茄时钟")
        icon_path = _get_icon_path()
        if icon_path is not None:
            self.setWindowIcon(QIcon(str(icon_path)))
        self.setMinimumSize(480, 360)
        self.setMaximumSize(800, 600)
        self.resize(600, 450)

        # 简单的暗色主题 + 居中大号时间
        self.setStyleSheet(
            """
            QWidget {
                background-color: #1e1e2f;
                color: #f5f5f5;
                font-family: "Segoe UI", "Microsoft YaHei", sans-serif;
            }
            QLabel#TitleLabel {
                font-size: 24px;
                font-weight: 600;
                letter-spacing: 2px;
            }
            QLabel#PhaseLabel {
                font-size: 18px;
                color: #d0d0e0;
                line-height: 1.8;
            }
            QLabel#TimeLabel {
                font-size: 64px;
                font-weight: 600;
                color: #ffb86c;
            }
            QLabel#StatusLabel {
                font-size: 14px;
                color: #b0b0c0;
            }
            QPushButton {
                font-size: 18px;
                padding: 8px 28px;
                border-radius: 20px;
                background-color: #6272a4;
                color: #f8f8f2;
                border: none;
            }
            QPushButton:hover {
                background-color: #7082c4;
            }
            QPushButton:pressed {
                background-color: #44475a;
            }
            QPushButton#StartButton {
                min-width: 72px;
                min-height: 72px;
                max-width: 72px;
                max-height: 72px;
                border-radius: 36px;
                padding: 0;
            }
            QPushButton#HistoryButton {
                font-size: 14px;
                padding: 8px 20px;
                border-radius: 12px;
                background-color: #44475a;
            }
            QPushButton#HistoryButton:hover {
                background-color: #55586b;
            }
            """
        )

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(24, 16, 24, 20)
        main_layout.setSpacing(14)
        main_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.title_label = QLabel("番茄时钟", self)
        self.title_label.setObjectName("TitleLabel")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.phase_label = QLabel(self)
        self.phase_label.setObjectName("PhaseLabel")
        self.phase_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.time_label = QLabel(self.format_time(self.remaining_seconds), self)
        self.time_label.setObjectName("TimeLabel")
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.status_label = QLabel("点击开始，执行下一阶段", self)
        self.status_label.setObjectName("StatusLabel")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.toggle_button = QPushButton(self)
        self.toggle_button.setObjectName("StartButton")
        self.toggle_button.setIconSize(QSize(36, 36))
        self._update_toggle_icon()
        self.toggle_button.clicked.connect(self.toggle_timer)  # type: ignore[arg-type]

        self.history_button = QPushButton("历史", self)
        self.history_button.setObjectName("HistoryButton")

        center_button_layout = QHBoxLayout()
        center_button_layout.addStretch()
        center_button_layout.addWidget(self.toggle_button)
        center_button_layout.addStretch()

        bottom_layout = QHBoxLayout()
        bottom_layout.addStretch()
        bottom_layout.addWidget(self.history_button)

        main_layout.addWidget(self.title_label)
        main_layout.addWidget(self.phase_label)
        main_layout.addStretch()
        main_layout.addWidget(self.time_label)
        main_layout.addWidget(self.status_label)
        main_layout.addStretch()
        main_layout.addLayout(center_button_layout)
        main_layout.addLayout(bottom_layout)

        self.update_phase_labels()

    def _init_timer(self) -> None:
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)  # type: ignore[arg-type]

    @staticmethod
    def format_time(seconds: int) -> str:
        hours = seconds // 3600
        minutes = (seconds % 3600) // 60
        secs = seconds % 60
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"

    def _update_toggle_icon(self) -> None:
        style = QApplication.style()
        if self.is_running:
            icon = style.standardIcon(QStyle.StandardPixmap.SP_MediaPause)
        else:
            icon = style.standardIcon(QStyle.StandardPixmap.SP_MediaPlay)
        self.toggle_button.setIcon(icon)

    def update_phase_labels(self) -> None:
        if self.current_phase == "study":
            current_text = "本阶段：学习"
            next_text = "下一阶段：休息"
        else:
            current_text = "本阶段：休息"
            next_text = "下一阶段：学习"
        self.phase_label.setText(f"{current_text}\n{next_text}")

    def toggle_timer(self) -> None:
        if self.is_running:
            self.pause_timer()
        else:
            self.start_timer()

    def start_timer(self) -> None:
        self.is_running = True
        self._update_toggle_icon()
        if self.current_phase == "study":
            self.status_label.setText("学习中...")
        else:
            self.status_label.setText("休息中...")
        self.timer.start()

    def pause_timer(self) -> None:
        self.is_running = False
        self._update_toggle_icon()
        self.status_label.setText("已暂停")
        self.timer.stop()

    def tick(self) -> None:
        if not self.is_running:
            return

        if self.remaining_seconds > 0:
            self.remaining_seconds -= 1
            self.time_label.setText(self.format_time(self.remaining_seconds))
        else:
            self.is_running = False
            self.timer.stop()
            self._update_toggle_icon()
            self.status_label.setText("上一阶段已结束，已暂停")

            if self.current_phase == "study":
                self.current_phase = "break"
                self.remaining_seconds = self.break_seconds
            else:
                self.current_phase = "study"
                self.remaining_seconds = self.study_seconds

            self.time_label.setText(self.format_time(self.remaining_seconds))
            self.update_phase_labels()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self.timer.isActive():
            self.timer.stop()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = PomodoroWindow()
    window.show()
    sys.exit(app.exec())