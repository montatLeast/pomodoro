import json
import sys
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QEvent, QTimer, Qt, QSize, QUrl
from PyQt6.QtGui import QIcon, QAction, QFont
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
    QLineEdit,
    QSpinBox,
    QSizePolicy,
    QLayout,
)

STUDY_SECONDS = 45 * 60  # 学习阶段默认时长
BREAK_SECONDS = 10 * 60  # 休息阶段默认时长

ICON_NAME = "icons8-tomato-16.ico"

DEFAULT_PHASE_SEQUENCE: list[dict[str, object]] = [
    {"name": "学习", "duration_seconds": STUDY_SECONDS, "music_dir": ""},
    {"name": "休息", "duration_seconds": BREAK_SECONDS, "music_dir": ""},
]

DEFAULT_SETTINGS: dict[str, object] = {
    "auto_continue": False,
    "auto_startup": False,
    "hide_on_minimize": False,
    "phase_loop": True,
    "phase_sequence": DEFAULT_PHASE_SEQUENCE,
}


def _default_phase_sequence() -> list[dict[str, object]]:
    return [dict(item) for item in DEFAULT_PHASE_SEQUENCE]


def _sanitize_phase_sequence(raw: object) -> list[dict[str, object]]:
    if not isinstance(raw, list):
        return _default_phase_sequence()

    phases: list[dict[str, object]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue

        name = str(item.get("name") or "").strip()
        if not name:
            name = f"阶段{len(phases) + 1}"

        try:
            duration_seconds = int(item.get("duration_seconds", 0))
        except (TypeError, ValueError):
            duration_seconds = 0
        if duration_seconds <= 0:
            duration_seconds = STUDY_SECONDS

        music_dir = str(item.get("music_dir") or "").strip()
        phases.append(
            {
                "name": name,
                "duration_seconds": duration_seconds,
                "music_dir": music_dir,
            }
        )

    return phases if phases else _default_phase_sequence()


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

    # 兼容旧版本的学习/休息音乐目录配置
    old_study_music = str(data.get("study_music_dir") or "")
    old_break_music = str(data.get("break_music_dir") or "")

    merged.update(data)
    phase_sequence = _sanitize_phase_sequence(merged.get("phase_sequence"))

    if phase_sequence and (old_study_music or old_break_music):
        if len(phase_sequence) >= 1 and not phase_sequence[0].get("music_dir"):
            phase_sequence[0]["music_dir"] = old_study_music
        if len(phase_sequence) >= 2 and not phase_sequence[1].get("music_dir"):
            phase_sequence[1]["music_dir"] = old_break_music

    merged["phase_sequence"] = phase_sequence
    merged["phase_loop"] = bool(merged.get("phase_loop", True))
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
        import winreg  # type: ignore[import]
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
        self.phase_sequence = _sanitize_phase_sequence(self.settings.get("phase_sequence"))
        self.phase_loop = bool(self.settings.get("phase_loop", True))
        self.settings["phase_sequence"] = self.phase_sequence
        self.settings["phase_loop"] = self.phase_loop
        save_settings(self.settings)

        self.current_phase_index = 0
        self.remaining_seconds = self._current_phase_duration_seconds()
        self.is_running = False

        # 当前阶段统计（按阶段记录）
        self.phase_session_start: datetime | None = None
        self.phase_pause_count = 0
        self.phase_pause_total_seconds = 0.0
        self.pause_start_time: datetime | None = None

        # 托盘与音乐
        self.tray_icon: QSystemTrayIcon | None = None
        self.sound = QSoundEffect(self)
        # 每首歌播放一次，结束后手动切到下一首
        self.sound.setLoopCount(1)
        self.sound.setVolume(0.5)
        # 播放状态变化时切歌
        self.sound.playingChanged.connect(self._on_sound_playing_changed)  # type: ignore[arg-type]
        self.current_music_phase_index: int | None = None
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
        self.setMaximumSize(1280, 960)
        self.resize(760, 560)

        # 简单的暗色主题 + 居中大号时间
        self.setStyleSheet(
            """
            QWidget {
                background-color: #1b1f2e;
                color: #f5f5f5;
                font-family: "Segoe UI", "Microsoft YaHei", sans-serif;
            }
            QLabel#TitleLabel {
                font-size: 24px;
                font-weight: 600;
                letter-spacing: 1px;
            }
            QLabel#PhaseLabel {
                font-size: 18px;
                color: #d8d9e7;
                line-height: 1.8;
            }
            QLabel#TimeLabel {
                font-size: 64px;
                font-weight: 600;
                color: #ffd08f;
            }
            QLabel#StatusLabel {
                font-size: 14px;
                color: #b9bbcf;
            }
            QPushButton {
                font-size: 18px;
                padding: 8px 28px;
                border-radius: 20px;
                background-color: #5b6ea6;
                color: #f8f8f2;
                border: none;
            }
            QPushButton:hover {
                background-color: #6a7fbe;
            }
            QPushButton:pressed {
                background-color: #46506e;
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
                background-color: #3f465f;
            }
            QPushButton#HistoryButton:hover {
                background-color: #4d5673;
            }
            QPushButton#PhaseSmallBtn {
                font-size: 13px;
                padding: 6px 10px;
                border-radius: 10px;
                background-color: #3f465f;
            }
            QPushButton#PhaseSmallBtn:hover {
                background-color: #4d5673;
            }
            QFrame#HistoryCard {
                background-color: #252b3d;
                border-radius: 14px;
                padding: 16px 20px;
                border: 1px solid #3a435f;
            }
            QFrame#PhaseCard {
                background-color: #252b3d;
                border-radius: 14px;
                padding: 12px 16px;
                border: 1px solid #3a435f;
            }
            QLabel#HistoryTimeLabel {
                font-size: 17px;
                font-weight: 600;
                color: #f5f5f5;
            }
            QLabel#HistoryPauseLabel {
                font-size: 15px;
                color: #a0a0b8;
            }
            QLabel#HistoryPhaseTag {
                font-size: 14px;
                font-weight: 600;
                color: #ffca7a;
                background-color: #323a55;
                border: 1px solid #4a567c;
                border-radius: 10px;
                padding: 4px 10px;
            }
            QLabel#PhaseMusicLabel {
                font-size: 12px;
                color: #a0a0b8;
            }
            QPushButton#HistoryBackButton {
                font-size: 16px;
                padding: 10px 24px;
            }
            QLineEdit {
                background-color: #202033;
                border: 1px solid #3f4060;
                border-radius: 8px;
                padding: 6px 8px;
            }
            QSpinBox {
                background-color: #202033;
                border: 1px solid #3f4060;
                border-radius: 8px;
                padding: 4px 6px;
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
        self.phase_label.setWordWrap(True)

        self.time_label = QLabel(self.format_time(self.remaining_seconds), self.main_page)
        self.time_label.setObjectName("TimeLabel")
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.status_label = QLabel("点击开始，执行下一阶段", self.main_page)
        self.status_label.setObjectName("StatusLabel")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setWordWrap(True)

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
        self._update_responsive_fonts()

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
        self.history_list_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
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
        layout.setSpacing(14)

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

        self.phase_loop_cb = QCheckBox("阶段轮换循环执行", self.settings_page)
        self.phase_loop_cb.setChecked(self.phase_loop)
        self.phase_loop_cb.toggled.connect(self._on_phase_loop_changed)  # type: ignore[arg-type]

        layout.addWidget(self.auto_continue_cb)
        layout.addWidget(self.auto_startup_cb)
        layout.addWidget(self.hide_on_minimize_cb)
        layout.addWidget(self.phase_loop_cb)

        phase_header = QHBoxLayout()
        phase_title = QLabel("阶段轮换（名称 / 时长 / 音乐 / 顺序）", self.settings_page)
        phase_title.setObjectName("StatusLabel")
        self.add_phase_btn = QPushButton("新增阶段", self.settings_page)
        self.add_phase_btn.setObjectName("HistoryButton")
        self.add_phase_btn.clicked.connect(self._add_phase)  # type: ignore[arg-type]
        phase_header.addWidget(phase_title, 1)
        phase_header.addWidget(self.add_phase_btn)
        layout.addLayout(phase_header)

        self.phase_scroll = QScrollArea(self.settings_page)
        self.phase_scroll.setWidgetResizable(True)
        self.phase_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.phase_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.phase_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; } "
            "QScrollBar:vertical { background: #252b3d; width: 10px; border-radius: 5px; margin: 0; } "
            "QScrollBar::handle:vertical { background: #5b6ea6; border-radius: 5px; min-height: 30px; } "
            "QScrollBar::handle:vertical:hover { background: #6a7fbe; } "
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; } "
        )

        self.phase_list_widget = QWidget()
        self.phase_list_layout = QVBoxLayout(self.phase_list_widget)
        self.phase_list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.phase_list_layout.setSpacing(10)
        self.phase_list_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        self.phase_scroll.setWidget(self.phase_list_widget)
        layout.addWidget(self.phase_scroll, 1)

        self._render_phase_rows()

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
        phase_name = str(rec.get("phase") or "阶段")
        pause_text = f"暂停{pause_count}次，共计{total_min}分钟"

        card = QFrame(self.history_list_widget)
        card.setObjectName("HistoryCard")
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        card_layout = QHBoxLayout(card)
        card_layout.setContentsMargins(20, 16, 20, 16)
        card_layout.setSpacing(14)

        time_lb = QLabel(time_range, card)
        time_lb.setObjectName("HistoryTimeLabel")
        time_lb.setWordWrap(True)
        pause_lb = QLabel(pause_text, card)
        pause_lb.setObjectName("HistoryPauseLabel")
        pause_lb.setWordWrap(True)
        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(time_lb)
        left.addWidget(pause_lb)
        card_layout.addLayout(left, 1)

        phase_lb = QLabel(phase_name, card)
        phase_lb.setObjectName("HistoryPhaseTag")
        phase_lb.setWordWrap(True)
        phase_lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        phase_lb.setMinimumWidth(88)
        phase_lb.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)
        card_layout.addWidget(phase_lb, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        return card

    def _show_history(self) -> None:
        self._refresh_history_list()
        self.stacked.setCurrentWidget(self.history_page)

    def _show_settings(self) -> None:
        self.phase_loop_cb.setChecked(self.phase_loop)
        self._render_phase_rows()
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

    def _current_phase(self) -> dict[str, object]:
        if not self.phase_sequence:
            self.phase_sequence = _default_phase_sequence()
            self.current_phase_index = 0
        if self.current_phase_index >= len(self.phase_sequence):
            self.current_phase_index = len(self.phase_sequence) - 1
        return self.phase_sequence[self.current_phase_index]

    def _phase_name(self, index: int) -> str:
        if index < 0 or index >= len(self.phase_sequence):
            return "阶段"
        name = str(self.phase_sequence[index].get("name") or "").strip()
        return name or f"阶段{index + 1}"

    def _current_phase_duration_seconds(self) -> int:
        phase = self._current_phase()
        try:
            seconds = int(phase.get("duration_seconds", STUDY_SECONDS))
        except (TypeError, ValueError):
            seconds = STUDY_SECONDS
        return max(1, seconds)

    def _save_phase_settings(self) -> None:
        self.settings["phase_sequence"] = self.phase_sequence
        self.settings["phase_loop"] = self.phase_loop
        save_settings(self.settings)

    def _short_path(self, text: str, max_len: int = 42) -> str:
        if len(text) <= max_len:
            return text
        return f"...{text[-(max_len - 3):]}"

    def _render_phase_rows(self) -> None:
        while self.phase_list_layout.count():
            child = self.phase_list_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        for index, phase in enumerate(self.phase_sequence):
            card = QFrame(self.phase_list_widget)
            card.setObjectName("PhaseCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(12, 10, 12, 10)
            card_layout.setSpacing(8)

            top = QHBoxLayout()
            name_edit = QLineEdit(card)
            name_edit.setPlaceholderText("阶段名称")
            name_edit.setText(str(phase.get("name") or ""))
            name_edit.textChanged.connect(  # type: ignore[arg-type]
                lambda text, i=index: self._on_phase_name_changed(i, text)
            )

            hour_spin = QSpinBox(card)
            hour_spin.setRange(0, 23)
            minute_spin = QSpinBox(card)
            minute_spin.setRange(0, 59)
            duration_seconds = int(phase.get("duration_seconds", STUDY_SECONDS))
            hours = duration_seconds // 3600
            minutes = (duration_seconds % 3600) // 60
            if hours == 0 and minutes == 0:
                minutes = 1
            hour_spin.setValue(hours)
            minute_spin.setValue(minutes)
            hour_spin.valueChanged.connect(  # type: ignore[arg-type]
                lambda _, i=index, h=hour_spin, m=minute_spin: self._on_phase_duration_changed(i, h.value(), m.value())
            )
            minute_spin.valueChanged.connect(  # type: ignore[arg-type]
                lambda _, i=index, h=hour_spin, m=minute_spin: self._on_phase_duration_changed(i, h.value(), m.value())
            )

            top.addWidget(QLabel(f"#{index + 1}", card))
            top.addWidget(name_edit, 1)
            top.addWidget(QLabel("时", card))
            top.addWidget(hour_spin)
            top.addWidget(QLabel("分", card))
            top.addWidget(minute_spin)
            card_layout.addLayout(top)

            music_row = QHBoxLayout()
            folder = str(phase.get("music_dir") or "")
            music_label = QLabel(
                f"音乐：{self._short_path(folder) if folder else '（未选择）'}",
                card,
            )
            music_label.setObjectName("PhaseMusicLabel")
            music_btn = QPushButton("选择音乐", card)
            music_btn.setObjectName("PhaseSmallBtn")
            music_btn.clicked.connect(  # type: ignore[arg-type]
                lambda _, i=index: self._pick_phase_music_dir(i)
            )
            music_row.addWidget(music_label, 1)
            music_row.addWidget(music_btn)
            card_layout.addLayout(music_row)

            op_row = QHBoxLayout()
            up_btn = QPushButton("上移", card)
            up_btn.setObjectName("PhaseSmallBtn")
            up_btn.setEnabled(index > 0)
            up_btn.clicked.connect(lambda _, i=index: self._move_phase_up(i))  # type: ignore[arg-type]

            down_btn = QPushButton("下移", card)
            down_btn.setObjectName("PhaseSmallBtn")
            down_btn.setEnabled(index < len(self.phase_sequence) - 1)
            down_btn.clicked.connect(lambda _, i=index: self._move_phase_down(i))  # type: ignore[arg-type]

            del_btn = QPushButton("删除", card)
            del_btn.setObjectName("PhaseSmallBtn")
            del_btn.setEnabled(len(self.phase_sequence) > 1)
            del_btn.clicked.connect(lambda _, i=index: self._remove_phase(i))  # type: ignore[arg-type]

            op_row.addWidget(up_btn)
            op_row.addWidget(down_btn)
            op_row.addWidget(del_btn)
            op_row.addStretch()
            card_layout.addLayout(op_row)

            self.phase_list_layout.addWidget(card)

        self.phase_list_layout.addStretch()

    def _on_phase_name_changed(self, index: int, text: str) -> None:
        if index >= len(self.phase_sequence):
            return
        self.phase_sequence[index]["name"] = text.strip() or f"阶段{index + 1}"
        self._save_phase_settings()
        self.update_phase_labels()
        if index == self.current_phase_index and self.is_running:
            self.status_label.setText(f"{self._phase_name(index)}中...")

    def _on_phase_duration_changed(self, index: int, hours: int, minutes: int) -> None:
        if index >= len(self.phase_sequence):
            return
        total_seconds = (hours * 3600) + (minutes * 60)
        if total_seconds <= 0:
            total_seconds = 60
        self.phase_sequence[index]["duration_seconds"] = total_seconds
        self._save_phase_settings()

        if not self.is_running and index == self.current_phase_index:
            self.remaining_seconds = total_seconds
            self.time_label.setText(self.format_time(self.remaining_seconds))
        self.update_phase_labels()

    def _pick_phase_music_dir(self, index: int) -> None:
        if index >= len(self.phase_sequence):
            return
        base = str(self.phase_sequence[index].get("music_dir") or _get_base_dir())
        folder = QFileDialog.getExistingDirectory(self, "选择音乐文件夹", base)
        if folder:
            self.phase_sequence[index]["music_dir"] = folder
            self._save_phase_settings()
            self._render_phase_rows()
            if index == self.current_phase_index and self.is_running:
                self._start_phase_music()

    def _add_phase(self) -> None:
        self.phase_sequence.append(
            {
                "name": f"阶段{len(self.phase_sequence) + 1}",
                "duration_seconds": STUDY_SECONDS,
                "music_dir": "",
            }
        )
        self._after_phase_structure_changed("已新增阶段，并重置到第一阶段")

    def _remove_phase(self, index: int) -> None:
        if len(self.phase_sequence) <= 1:
            self.status_label.setText("至少保留一个阶段")
            return
        if index >= len(self.phase_sequence):
            return
        self.phase_sequence.pop(index)
        self._after_phase_structure_changed("已删除阶段，并重置到第一阶段")

    def _move_phase_up(self, index: int) -> None:
        if index <= 0 or index >= len(self.phase_sequence):
            return
        self.phase_sequence[index - 1], self.phase_sequence[index] = (
            self.phase_sequence[index],
            self.phase_sequence[index - 1],
        )
        self._after_phase_structure_changed("已调整顺序，并重置到第一阶段")

    def _move_phase_down(self, index: int) -> None:
        if index < 0 or index >= len(self.phase_sequence) - 1:
            return
        self.phase_sequence[index + 1], self.phase_sequence[index] = (
            self.phase_sequence[index],
            self.phase_sequence[index + 1],
        )
        self._after_phase_structure_changed("已调整顺序，并重置到第一阶段")

    def _after_phase_structure_changed(self, status: str) -> None:
        self.is_running = False
        self.timer.stop()
        self._stop_music()
        self._reset_phase_session_tracking()

        self.current_phase_index = 0
        self.remaining_seconds = self._current_phase_duration_seconds()
        self.time_label.setText(self.format_time(self.remaining_seconds))
        self.status_label.setText(status)
        self._update_toggle_icon()
        self.update_phase_labels()

        self._save_phase_settings()
        self._render_phase_rows()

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

    def _on_phase_loop_changed(self, checked: bool) -> None:
        self.phase_loop = bool(checked)
        self._save_phase_settings()
        self.update_phase_labels()

    def _start_phase_music(self) -> None:
        folder = str(self._current_phase().get("music_dir") or "")
        if not folder:
            self._stop_music()
            return
        files = sorted(Path(folder).glob("*.wav"))
        if not files:
            self._stop_music()
            return
        self.current_music_phase_index = self.current_phase_index
        self.music_files = files
        self.music_index %= len(self.music_files)
        self._play_current_track()

    def _stop_music(self) -> None:
        self.sound.stop()
        self.current_music_phase_index = None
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
            and self.current_phase_index == self.current_music_phase_index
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

    def _update_responsive_fonts(self) -> None:
        width = max(self.width(), 480)

        time_font = QFont(self.time_label.font())
        time_font.setPointSize(max(34, min(64, width // 10)))
        self.time_label.setFont(time_font)

        phase_font = QFont(self.phase_label.font())
        phase_font.setPointSize(max(13, min(18, width // 42)))
        self.phase_label.setFont(phase_font)

        status_font = QFont(self.status_label.font())
        status_font.setPointSize(max(11, min(14, width // 60)))
        self.status_label.setFont(status_font)

    def update_phase_labels(self) -> None:
        if self.current_phase_index < len(self.phase_sequence) - 1:
            next_name = self._phase_name(self.current_phase_index + 1)
        elif self.phase_loop:
            next_name = self._phase_name(0)
        else:
            next_name = "无（循环关闭）"
        current_text = f"本阶段：{self._phase_name(self.current_phase_index)}"
        next_text = f"下一阶段：{next_name}"
        self.phase_label.setText(f"{current_text}\n{next_text}")

    def toggle_timer(self) -> None:
        if self.is_running:
            self.pause_timer()
        else:
            self.start_timer()

    def start_timer(self) -> None:
        now = datetime.now()
        if self.phase_session_start is None:
            self.phase_session_start = now
        if self.pause_start_time is not None:
            self.phase_pause_total_seconds += (now - self.pause_start_time).total_seconds()
            self.pause_start_time = None
        self.is_running = True
        self._update_toggle_icon()
        self.status_label.setText(f"{self._phase_name(self.current_phase_index)}中...")
        self.timer.start()
        self._start_phase_music()

    def pause_timer(self) -> None:
        self.phase_pause_count += 1
        self.pause_start_time = datetime.now()
        self.is_running = False
        self._update_toggle_icon()
        self.status_label.setText("已暂停")
        self.timer.stop()
        self._stop_music()

    def _reset_phase_session_tracking(self) -> None:
        self.phase_session_start = None
        self.phase_pause_count = 0
        self.phase_pause_total_seconds = 0.0
        self.pause_start_time = None

    def _finalize_current_phase_session(self, end_time: datetime | None = None) -> None:
        if self.phase_session_start is None:
            return
        if end_time is None:
            end_time = datetime.now()
        if self.pause_start_time is not None:
            self.phase_pause_total_seconds += (end_time - self.pause_start_time).total_seconds()
            self.pause_start_time = None
        records = load_history()
        records.append(
            {
                "phase": self._phase_name(self.current_phase_index),
                "start": self.phase_session_start.isoformat(),
                "end": end_time.isoformat(),
                "pause_count": self.phase_pause_count,
                "total_pause_minutes": int(self.phase_pause_total_seconds // 60),
            }
        )
        save_history(records)
        self._reset_phase_session_tracking()

    def _advance_phase(self) -> bool:
        if self.current_phase_index < len(self.phase_sequence) - 1:
            self.current_phase_index += 1
            self.remaining_seconds = self._current_phase_duration_seconds()
            return True
        if self.phase_loop:
            self.current_phase_index = 0
            self.remaining_seconds = self._current_phase_duration_seconds()
            return True
        self.remaining_seconds = self._current_phase_duration_seconds()
        return False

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
            self._stop_music()
            self._finalize_current_phase_session()
            advanced = self._advance_phase()

            self.time_label.setText(self.format_time(self.remaining_seconds))
            self.update_phase_labels()

            if advanced:
                self.status_label.setText("上一阶段已结束，已暂停")
            else:
                self.status_label.setText("全部阶段已完成")

            if advanced and self.settings.get("auto_continue", False):
                self.start_timer()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        self._update_responsive_fonts()
        super().resizeEvent(event)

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
        if self.phase_session_start is not None:
            self._finalize_current_phase_session()
        self._stop_music()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = PomodoroWindow()
    window.show()
    sys.exit(app.exec())
