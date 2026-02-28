import sys

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtWidgets import (
    QApplication,
    QWidget,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QHBoxLayout,
)

POMODORO_SECONDS = 25 * 60  # 25 分钟


class PomodoroWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()

        self.remaining_seconds = POMODORO_SECONDS
        self.is_running = False

        self._init_ui()
        self._init_timer()

    def _init_ui(self) -> None:
        self.setWindowTitle("番茄时钟")
        self.setFixedSize(340, 260)

        # 简单的暗色主题 + 居中大号时间
        self.setStyleSheet(
            """
            QWidget {
                background-color: #1e1e2f;
                color: #f5f5f5;
                font-family: "Segoe UI", "Microsoft YaHei", sans-serif;
            }
            QLabel#TitleLabel {
                font-size: 20px;
                font-weight: 600;
                letter-spacing: 2px;
            }
            QLabel#TimeLabel {
                font-size: 56px;
                font-weight: 600;
                color: #ffb86c;
            }
            QLabel#StatusLabel {
                font-size: 12px;
                color: #b0b0c0;
            }
            QPushButton {
                font-size: 16px;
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
            """
        )

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(24, 20, 24, 24)
        main_layout.setSpacing(18)
        main_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.title_label = QLabel("番茄专注计时", self)
        self.title_label.setObjectName("TitleLabel")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.time_label = QLabel(self.format_time(self.remaining_seconds), self)
        self.time_label.setObjectName("TimeLabel")
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.status_label = QLabel("点击开始，专注 25 分钟", self)
        self.status_label.setObjectName("StatusLabel")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.toggle_button = QPushButton("开始", self)
        self.toggle_button.clicked.connect(self.toggle_timer)  # type: ignore[arg-type]

        button_layout = QHBoxLayout()
        button_layout.addStretch()
        button_layout.addWidget(self.toggle_button)
        button_layout.addStretch()

        main_layout.addWidget(self.title_label)
        main_layout.addStretch()
        main_layout.addWidget(self.time_label)
        main_layout.addWidget(self.status_label)
        main_layout.addStretch()
        main_layout.addLayout(button_layout)

    def _init_timer(self) -> None:
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)  # type: ignore[arg-type]

    @staticmethod
    def format_time(seconds: int) -> str:
        minutes = seconds // 60
        secs = seconds % 60
        return f"{minutes:02d}:{secs:02d}"

    def toggle_timer(self) -> None:
        if self.is_running:
            self.pause_timer()
        else:
            self.start_timer()

    def start_timer(self) -> None:
        # 如果已经跑完一轮，重新从 25 分钟开始
        if self.remaining_seconds <= 0:
            self.remaining_seconds = POMODORO_SECONDS
            self.time_label.setText(self.format_time(self.remaining_seconds))

        self.is_running = True
        self.toggle_button.setText("暂停")
        self.status_label.setText("专注中...")
        self.timer.start()

    def pause_timer(self) -> None:
        self.is_running = False
        self.toggle_button.setText("开始")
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
            self.toggle_button.setText("开始")
            self.status_label.setText("番茄完成！可以休息一下了")

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self.timer.isActive():
            self.timer.stop()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = PomodoroWindow()
    window.show()
    sys.exit(app.exec())