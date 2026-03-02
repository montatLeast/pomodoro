import json
import sys
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QEvent, QTimer, Qt, QSize, QUrl
from PyQt6.QtGui import QIcon, QAction
from PyQt6.QtMultimedia import QSoundEffect
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QCheckBox,
    QFrame,
    QMenu,
    QScrollArea,
    QStyle,
    QSystemTrayIcon,
    QWidget,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QHBoxLayout,
    QStackedWidget,
)

STUDY_SECONDS = 60  # 学习 45 分钟
BREAK_SECONDS = 60  # 休息 10 分钟

ICON_NAME = "icons8-tomato-16.ico"

DEFAULT_SETTINGS: dict[str, object] = {
    "auto_continue": False,
    "auto_startup": False,
    "hide_on_minimize": False,
    "study_music_dir": "",
    "break_music_dir": "",
}


def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


def _get_icon_path() -> Path | None:
    """返回图标路径，支持本地运行与 PyInstaller 打包后的 exe。"""
    base = _get_base_dir()
    path = base / "icons" / ICON_NAME
    return path if path.exists() else None


def _get_history_path() -> Path:
    """历史记录 JSON 文件路径。"""
    return _get_base_dir() / "pomodoro_history.json"


def load_history() -> list[dict]:
    path = _get_history_path()
    if not path.exists():
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return []


def save_history(records: list[dict]) -> None:
    path = _get_history_path()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)


def _get_settings_path() -> Path:
    base = _get_base_dir()
    settings_dir = base / "settings"
    settings_dir.mkdir(exist_ok=True)
    return settings_dir / "settings.json"


def load_settings() -> dict:
    path = _get_settings_path()
    if not path.exists():
        return DEFAULT_SETTINGS.copy()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return DEFAULT_SETTINGS.copy()
    merged = DEFAULT_SETTINGS.copy()
    merged.update(data)
    return merged


def save_settings(settings: dict) -> None:
    path = _get_settings_path()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(settings, f, ensure_ascii=False, indent=2)


def set_autostart(enabled: bool) -> None:
    """在 Windows 下设置/取消开机自启动，其它平台忽略。"""
    if sys.platform != "win32":
        return
    try:
        import winreg  # type: ignore[import]PomodoroWindow._on_sound_playing_changed
    except Exception:
        return

    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    app_name = "PomodoroTimer"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                if getattr(sys, "frozen", False):
                    target = Path(sys.executable).resolve()
                    value = f'"{target}"'
                else:
                    script = Path(__file__).resolve()
                    value = f'"{sys.executable}" "{script}"'
                winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, value)
            else:
                try:
                    winreg.DeleteValue(key, app_name)
                except FileNotFoundError:
                    pass
    except OSError:
        # 注册表访问失败时静默忽略
        return


class PomodoroWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()

        self.settings = load_settings()

        self.study_seconds = STUDY_SECONDS
        self.break_seconds = BREAK_SECONDS
        self.current_phase = "study"  # "study" 或 "break"

        self.remaining_seconds = self.study_seconds
        self.is_running = False

        # 学习阶段统计（仅在学习阶段记录）
        self.study_session_start: datetime | None = None
        self.study_pause_count = 0
        self.study_pause_total_seconds = 0.0
        self.pause_start_time: datetime | None = None

        # 托盘与音乐
        self.tray_icon: QSystemTrayIcon | None = None
        self.sound = QSoundEffect(self)
        # 每首歌播放一次，结束后手动切到下一首
        self.sound.setLoopCount(1)
        self.sound.setVolume(0.5)
        # 播放状态变化时切歌
        self.sound.playingChanged.connect(self._on_sound_playing_changed)  # type: ignore[arg-type]
        self.current_music_phase: str | None = None
        self.music_files: list[Path] = []
        self.music_index: int = 0

        self._init_ui()
        self._init_timer()
        self._init_tray()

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
            QFrame#HistoryCard {
                background-color: #2d2d3f;
                border-radius: 14px;
                padding: 16px 20px;
                border: 1px solid #3d3d4f;
            }
            QLabel#HistoryTimeLabel {
                font-size: 18px;
                font-weight: 600;
                color: #f5f5f5;
            }
            QLabel#HistoryPauseLabel {
                font-size: 15px;
                color: #a0a0b8;
            }
            QLabel#HistoryPhaseTag {
                font-size: 16px;
                font-weight: 600;
                color: #ffb86c;
            }
            QPushButton#HistoryBackButton {
                font-size: 16px;
                padding: 10px 24px;
            }
            """
        )

        self.stacked = QStackedWidget(self)
        self.main_page = QWidget()
        main_layout = QVBoxLayout(self.main_page)
        main_layout.setContentsMargins(24, 16, 24, 20)
        main_layout.setSpacing(14)
        main_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.title_label = QLabel("番茄时钟", self.main_page)
        self.title_label.setObjectName("TitleLabel")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.phase_label = QLabel(self.main_page)
        self.phase_label.setObjectName("PhaseLabel")
        self.phase_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.time_label = QLabel(self.format_time(self.remaining_seconds), self.main_page)
        self.time_label.setObjectName("TimeLabel")
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.status_label = QLabel("点击开始，执行下一阶段", self.main_page)
        self.status_label.setObjectName("StatusLabel")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.settings_button = QPushButton("设置", self.main_page)
        self.settings_button.setObjectName("HistoryButton")
        self.settings_button.clicked.connect(self._show_settings)  # type: ignore[arg-type]

        header_layout = QHBoxLayout()
        header_layout.addWidget(self.title_label, 1, Qt.AlignmentFlag.AlignCenter)
        header_layout.addWidget(self.settings_button, 0, Qt.AlignmentFlag.AlignRight)

        self.toggle_button = QPushButton(self.main_page)
        self.toggle_button.setObjectName("StartButton")
        self.toggle_button.setIconSize(QSize(36, 36))
        self._update_toggle_icon()
        self.toggle_button.clicked.connect(self.toggle_timer)  # type: ignore[arg-type]

        self.history_button = QPushButton("历史", self.main_page)
        self.history_button.setObjectName("HistoryButton")
        self.history_button.clicked.connect(self._show_history)  # type: ignore[arg-type]

        center_button_layout = QHBoxLayout()
        center_button_layout.addStretch()
        center_button_layout.addWidget(self.toggle_button)
        center_button_layout.addStretch()

        bottom_layout = QHBoxLayout()
        bottom_layout.addStretch()
        bottom_layout.addWidget(self.history_button)

        main_layout.addLayout(header_layout)
        main_layout.addWidget(self.phase_label)
        main_layout.addStretch()
        main_layout.addWidget(self.time_label)
        main_layout.addWidget(self.status_label)
        main_layout.addStretch()
        main_layout.addLayout(center_button_layout)
        main_layout.addLayout(bottom_layout)

        self.update_phase_labels()

        self.stacked.addWidget(self.main_page)
        self._build_history_page()
        self.stacked.addWidget(self.history_page)
        self._build_settings_page()
        self.stacked.addWidget(self.settings_page)

        top_layout = QVBoxLayout(self)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.addWidget(self.stacked)

    def _build_history_page(self) -> None:
        self.history_page = QWidget()
        page_layout = QVBoxLayout(self.history_page)
        page_layout.setContentsMargins(24, 20, 24, 24)
        page_layout.setSpacing(20)

        back_btn = QPushButton("← 返回", self.history_page)
        back_btn.setObjectName("HistoryBackButton")
        back_btn.clicked.connect(lambda: self.stacked.setCurrentWidget(self.main_page))  # type: ignore[arg-type]

        title = QLabel("历史记录", self.history_page)
        title.setObjectName("TitleLabel")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        header = QHBoxLayout()
        header.addWidget(back_btn)
        header.addWidget(title, 1)
        header.addStretch()
        page_layout.addLayout(header)

        scroll_area = QScrollArea(self.history_page)
        scroll_area.setWidgetResizable(True)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        scroll_area.setStyleSheet(
            "QScrollArea { background: transparent; border: none; } "
            "QScrollBar:vertical { background: #2d2d3f; width: 10px; border-radius: 5px; margin: 0; } "
            "QScrollBar::handle:vertical { background: #6272a4; border-radius: 5px; min-height: 30px; } "
            "QScrollBar::handle:vertical:hover { background: #7082c4; } "
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; } "
        )

        self.history_list_widget = QWidget()
        self.history_list_layout = QVBoxLayout(self.history_list_widget)
        self.history_list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.history_list_layout.setSpacing(16)
        scroll_area.setWidget(self.history_list_widget)

        scroll_to_bottom_btn = QPushButton("↓", self.history_page)
        scroll_to_bottom_btn.setFixedSize(52, 52)
        scroll_to_bottom_btn.setObjectName("StartButton")
        scroll_to_bottom_btn.clicked.connect(  # type: ignore[arg-type]
            lambda: scroll_area.verticalScrollBar().setValue(
                scroll_area.verticalScrollBar().maximum()
            )
        )

        body = QHBoxLayout()
        body.addWidget(scroll_area, 1)
        body.addWidget(scroll_to_bottom_btn, 0, Qt.AlignmentFlag.AlignCenter)
        page_layout.addLayout(body, 1)

        self._refresh_history_list()

    def _build_settings_page(self) -> None:
        self.settings_page = QWidget()
        layout = QVBoxLayout(self.settings_page)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(18)

        back_btn = QPushButton("← 返回", self.settings_page)
        back_btn.setObjectName("HistoryBackButton")
        back_btn.clicked.connect(lambda: self.stacked.setCurrentWidget(self.main_page))  # type: ignore[arg-type]

        title = QLabel("设置", self.settings_page)
        title.setObjectName("TitleLabel")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        header = QHBoxLayout()
        header.addWidget(back_btn)
        header.addWidget(title, 1)
        header.addStretch()
        layout.addLayout(header)

        self.auto_continue_cb = QCheckBox("自动执行下一阶段", self.settings_page)
        self.auto_continue_cb.setChecked(bool(self.settings.get("auto_continue", False)))
        self.auto_continue_cb.toggled.connect(self._on_auto_continue_changed)  # type: ignore[arg-type]

        self.auto_startup_cb = QCheckBox("开机自动启动", self.settings_page)
        self.auto_startup_cb.setChecked(bool(self.settings.get("auto_startup", False)))
        self.auto_startup_cb.toggled.connect(self._on_auto_startup_changed)  # type: ignore[arg-type]

        self.hide_on_minimize_cb = QCheckBox("最小化时隐藏到任务栏", self.settings_page)
        self.hide_on_minimize_cb.setChecked(bool(self.settings.get("hide_on_minimize", False)))
        self.hide_on_minimize_cb.toggled.connect(self._on_hide_on_minimize_changed)  # type: ignore[arg-type]

        layout.addWidget(self.auto_continue_cb)
        layout.addWidget(self.auto_startup_cb)
        layout.addWidget(self.hide_on_minimize_cb)

        self.study_music_label = QLabel("学习阶段音乐文件夹：", self.settings_page)
        self.study_music_btn = QPushButton("选择文件夹", self.settings_page)
        self.study_music_btn.setObjectName("HistoryButton")
        self.study_music_btn.clicked.connect(  # type: ignore[arg-type]
            lambda: self._pick_music_dir("study_music_dir")
        )

        self.break_music_label = QLabel("休息阶段音乐文件夹：", self.settings_page)
        self.break_music_btn = QPushButton("选择文件夹", self.settings_page)
        self.break_music_btn.setObjectName("HistoryButton")
        self.break_music_btn.clicked.connect(  # type: ignore[arg-type]
            lambda: self._pick_music_dir("break_music_dir")
        )

        layout.addSpacing(10)
        layout.addWidget(self.study_music_label)
        layout.addWidget(self.study_music_btn)
        layout.addWidget(self.break_music_label)
        layout.addWidget(self.break_music_btn)

        layout.addStretch()

        self._refresh_music_labels()

    def _refresh_history_list(self) -> None:
        while self.history_list_layout.count():
            child = self.history_list_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
        for rec in reversed(load_history()):
            card = self._make_history_card(rec)
            self.history_list_layout.addWidget(card)

    def _make_history_card(self, rec: dict) -> QFrame:
        start = datetime.fromisoformat(rec["start"])
        end = datetime.fromisoformat(rec["end"])
        time_range = f"{start.strftime('%b %d, %H:%M')} - {end.strftime('%H:%M')}"
        pause_count = rec.get("pause_count", 0)
        total_min = rec.get("total_pause_minutes", 0)
        pause_text = f"暂停{pause_count}次，共计{total_min}分钟"

        card = QFrame(self.history_list_widget)
        card.setObjectName("HistoryCard")
        card.setMinimumHeight(72)
        card_layout = QHBoxLayout(card)
        card_layout.setContentsMargins(20, 16, 20, 16)
        card_layout.setSpacing(20)

        time_lb = QLabel(time_range, card)
        time_lb.setObjectName("HistoryTimeLabel")
        pause_lb = QLabel(pause_text, card)
        pause_lb.setObjectName("HistoryPauseLabel")
        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(time_lb)
        left.addWidget(pause_lb)
        card_layout.addLayout(left, 1)

        phase_lb = QLabel("学习", card)
        phase_lb.setObjectName("HistoryPhaseTag")
        card_layout.addWidget(phase_lb, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return card

    def _show_history(self) -> None:
        self._refresh_history_list()
        self.stacked.setCurrentWidget(self.history_page)

    def _show_settings(self) -> None:
        self._refresh_music_labels()
        self.stacked.setCurrentWidget(self.settings_page)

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

    def _init_tray(self) -> None:
        icon = self.windowIcon()
        if icon.isNull():
            return
        self.tray_icon = QSystemTrayIcon(icon, self)
        menu = QMenu(self)
        show_action = QAction("显示窗口", self)
        quit_action = QAction("退出", self)
        show_action.triggered.connect(self._restore_from_tray)  # type: ignore[arg-type]
        quit_action.triggered.connect(QApplication.instance().quit)  # type: ignore[arg-type]
        menu.addAction(show_action)
        menu.addSeparator()
        menu.addAction(quit_action)
        self.tray_icon.setContextMenu(menu)
        self.tray_icon.activated.connect(self._on_tray_activated)  # type: ignore[arg-type]

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.activateWindow()
        if self.tray_icon is not None:
            self.tray_icon.hide()

    def _refresh_music_labels(self) -> None:
        study_dir = str(self.settings.get("study_music_dir") or "")
        break_dir = str(self.settings.get("break_music_dir") or "")
        self.study_music_label.setText(
            f"学习阶段音乐文件夹：{study_dir if study_dir else '（未选择）'}"
        )
        self.break_music_label.setText(
            f"休息阶段音乐文件夹：{break_dir if break_dir else '（未选择）'}"
        )

    def _pick_music_dir(self, key: str) -> None:
        base = str(self.settings.get(key) or _get_base_dir())
        folder = QFileDialog.getExistingDirectory(self, "选择音乐文件夹", base)
        if folder:
            self.settings[key] = folder
            save_settings(self.settings)
            self._refresh_music_labels()

    def _on_auto_continue_changed(self, checked: bool) -> None:
        self.settings["auto_continue"] = bool(checked)
        save_settings(self.settings)

    def _on_auto_startup_changed(self, checked: bool) -> None:
        self.settings["auto_startup"] = bool(checked)
        save_settings(self.settings)
        set_autostart(checked)

    def _on_hide_on_minimize_changed(self, checked: bool) -> None:
        self.settings["hide_on_minimize"] = bool(checked)
        save_settings(self.settings)

    def _start_phase_music(self) -> None:
        key = "study_music_dir" if self.current_phase == "study" else "break_music_dir"
        folder = str(self.settings.get(key) or "")
        if not folder:
            self._stop_music()
            return
        files = sorted(Path(folder).glob("*.wav"))
        if not files:
            self._stop_music()
            return
        self.current_music_phase = self.current_phase
        self.music_files = files
        self.music_index %= len(self.music_files)
        self._play_current_track()

    def _stop_music(self) -> None:
        self.sound.stop()
        self.current_music_phase = None
        self.music_files = []
        self.music_index = 0

    def _play_current_track(self) -> None:
        if not self.music_files:
            return
        path = self.music_files[self.music_index]
        self.sound.setSource(QUrl.fromLocalFile(str(path)))
        self.sound.play()

    def _on_sound_playing_changed(self) -> None:
        # 一首歌播放结束 (playing 由 True -> False) 后，自动切换到文件夹中的下一首
        if (
            not self.sound.isPlaying()
            and self.is_running
            and self.current_phase == self.current_music_phase
            and self.music_files
        ):
            self.music_index = (self.music_index + 1) % len(self.music_files)
            self._play_current_track()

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
        now = datetime.now()
        if self.current_phase == "study":
            if self.study_session_start is None:
                self.study_session_start = now
            if self.pause_start_time is not None:
                self.study_pause_total_seconds += (now - self.pause_start_time).total_seconds()
                self.pause_start_time = None
        self.is_running = True
        self._update_toggle_icon()
        if self.current_phase == "study":
            self.status_label.setText("学习中...")
        else:
            self.status_label.setText("休息中...")
        self.timer.start()
        self._start_phase_music()

    def pause_timer(self) -> None:
        if self.current_phase == "study":
            self.study_pause_count += 1
            self.pause_start_time = datetime.now()
        self.is_running = False
        self._update_toggle_icon()
        self.status_label.setText("已暂停")
        self.timer.stop()
        self._stop_music()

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
            self._stop_music()

            if self.current_phase == "study":
                self._finalize_study_session()
                self.current_phase = "break"
                self.remaining_seconds = self.break_seconds
            else:
                self.current_phase = "study"
                self.remaining_seconds = self.study_seconds

            self.time_label.setText(self.format_time(self.remaining_seconds))
            self.update_phase_labels()

            if self.settings.get("auto_continue", False):
                self.start_timer()

    def _finalize_study_session(self, end_time: datetime | None = None) -> None:
        if self.study_session_start is None:
            return
        if end_time is None:
            end_time = datetime.now()
        if self.pause_start_time is not None:
            self.study_pause_total_seconds += (end_time - self.pause_start_time).total_seconds()
            self.pause_start_time = None
        records = load_history()
        records.append(
            {
                "start": self.study_session_start.isoformat(),
                "end": end_time.isoformat(),
                "pause_count": self.study_pause_count,
                "total_pause_minutes": int(self.study_pause_total_seconds // 60),
            }
        )
        save_history(records)
        self.study_session_start = None
        self.study_pause_count = 0
        self.study_pause_total_seconds = 0.0
        self.pause_start_time = None

    def changeEvent(self, event: QEvent) -> None:  # type: ignore[override]
        if event.type() == QEvent.Type.WindowStateChange:
            if self.isMinimized() and self.settings.get("hide_on_minimize", False):
                self.hide()
                if self.tray_icon is not None:
                    self.tray_icon.show()
        super().changeEvent(event)

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self.timer.isActive():
            self.timer.stop()
        if self.current_phase == "study":
            self._finalize_study_session()
        self._stop_music()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = PomodoroWindow()
    window.show()
    sys.exit(app.exec())