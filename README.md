# Pomodoro 番茄时钟 (PyQt6)

一个基于 **PyQt6** 的简洁番茄时钟桌面应用，支持 Windows 打包为独立的 `.exe`，并通过 **GitHub Actions** 自动发布到 GitHub Releases。

## 功能特性

- **自定义阶段轮换**：可自定义阶段名称、顺序、时长、音乐目录。
- **可选循环执行**：可配置阶段序列是否循环（例如 A -> B -> C -> A ...）。
- **开始 / 暂停**：一键切换计时状态，支持自动执行下一阶段。
- **阶段音乐播放**：按当前阶段播放对应文件夹中的 `.wav`，并自动切歌。
- **历史记录页优化**：历史项数量增多时自动滚动，不会因挤压导致文字不可见。
- **响应式显示**：窗口缩放时主界面核心文字字号会动态调整，减少文本挤压问题。

## 运行环境

- Python 3.11（或兼容的 3.x 版本）
- Windows 10/11

## 本地运行

1. 克隆或下载本项目代码：

```bash
git clone https://github.com/<your-name>/pomodoro.git
cd pomodoro
```

2. 创建并激活虚拟环境（示例为 PowerShell）：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

3. 安装依赖：

```bash
pip install -r requirements.txt
```

4. 运行应用：

```bash
python pomodoro.py
```

将番茄图标 `icons8-tomato-16.ico` 放入 `icons/` 目录，可显示在窗口标题栏和任务栏。
<a target="_blank" href="https://icons8.com/icon/80746/tomato">Tomato</a> icon by <a target="_blank" href="https://icons8.com">Icons8</a>

## 本地打包为 EXE

如果你想在本地打包一个可执行文件（无需 Python 环境即可运行）：

```bash
pip install pyinstaller
pyinstaller --onefile --name pomodoro --noconsole --icon icons/icons8-tomato-16.ico --add-data "icons/icons8-tomato-16.ico;icons" pomodoro.py
```

打包完成后，`dist/pomodoro.exe` 即为可分发的可执行文件。

## GitHub Actions 自动发布

仓库中已配置 workflow：`.github/workflows/build-release.yml`，功能：

- 当推送以 `v*` 命名的 tag（例如 `v1.0.0`）时触发。
- 在 `windows-latest` 上安装依赖并使用 PyInstaller 打包为 `pomodoro.exe`。
- 自动创建对应 tag 的 GitHub Release。
- 将 `pomodoro.exe` 作为二进制附件上传到该 Release 中。

使用方式（示例）：

```bash
git tag v1.0.0
git push origin v1.0.0
```

推送 tag 后，在 GitHub 仓库的 **Actions** 和 **Releases** 页面可以看到构建和发布结果。

## 开发说明

- 主程序入口：`pomodoro.py`
- 依赖管理：`requirements.txt`
- Git 忽略规则：`.gitignore`

### 设置与历史

- 设置文件：`settings/settings.json`（自动创建，包含自动执行下一阶段、开机自启、最小化到托盘、阶段循环开关、阶段序列等配置）
- 历史记录文件：`pomodoro_history.json`（记录每个阶段的开始/结束时间、暂停次数、暂停总时长、阶段名）

### 阶段配置与音乐

- 在设置页可新增/删除阶段，并支持上移/下移来调整执行顺序
- 每个阶段支持配置：
  - 阶段名称
  - 时长（小时/分钟）
  - 音乐文件夹
- 当前阶段会按文件名顺序循环播放对应文件夹下的所有 `.wav` 音乐

欢迎根据个人需求继续扩展提醒方式、统计维度或主题样式。若你在使用或构建过程中遇到问题，可以在 Issues 中反馈。 

