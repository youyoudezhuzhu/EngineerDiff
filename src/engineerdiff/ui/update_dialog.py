"""检查更新与便携版在线更新界面。"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QThread, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from .. import update, version
from . import theme


class UpdateCheckWorker(QThread):
    found = Signal(object)
    up_to_date = Signal()
    failed = Signal(str)

    def run(self) -> None:  # noqa: D401 - QThread API
        try:
            info = update.check_for_update(version.__version__)
        except update.UpdateError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001 - UI 需要展示所有失败
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            if info is None:
                self.up_to_date.emit()
            else:
                self.found.emit(info)


class UpdateDownloadWorker(QThread):
    progress = Signal(int, str)
    ready = Signal(str)
    failed = Signal(str)

    def __init__(self, info: update.UpdateInfo, work_dir: str, parent=None) -> None:
        super().__init__(parent)
        self._info = info
        self._work_dir = work_dir
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:  # noqa: D401 - QThread API
        try:
            staging = update.download_update(
                self._info,
                self._work_dir,
                progress=lambda percent, message: self.progress.emit(percent, message),
                cancel=lambda: self._cancelled,
            )
        except update.UpdateError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001 - 下载/解压失败都要可展示
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            self.ready.emit(str(staging))


def _style_dialog(dialog: QDialog, title: QLabel, meta: QLabel, note: QLabel) -> None:
    p = theme.palette()
    dialog.setStyleSheet(f"QDialog {{ background:{p.card_bg}; }}")
    title.setStyleSheet(f"font-size:17pt;font-weight:600;color:{p.text};")
    meta.setStyleSheet(f"color:{p.text_secondary};")
    note.setStyleSheet(f"color:{p.text_secondary};font-size:9.5pt;")


class UpdateDialog(QDialog):
    """展示新版本信息；便携版可直接下载、校验并安装。"""

    def __init__(self, info: update.UpdateInfo, parent=None) -> None:
        super().__init__(parent)
        self._info = info
        self._worker: UpdateDownloadWorker | None = None
        self._temp_dir = ""
        self._handed_off = False
        self.setWindowTitle("软件更新")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(560)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 18)
        root.setSpacing(10)

        self.lbl_title = QLabel(f"发现新版本 v{info.version}")
        root.addWidget(self.lbl_title)
        self.lbl_meta = QLabel(f"当前版本 v{version.__version__}  ·  最新版本 v{info.version}")
        root.addWidget(self.lbl_meta)
        self.lbl_note = QLabel(
            "更新来自 GitHub Releases 官方仓库。下载完成后会校验 SHA-256，"
            "仅替换程序文件；你的工程文件、设置和 OCR 缓存不会被修改。"
        )
        self.lbl_note.setWordWrap(True)
        root.addWidget(self.lbl_note)

        self.lbl_asset = QLabel(f"更新包：{info.asset_name}")
        self.lbl_asset.setWordWrap(True)
        root.addWidget(self.lbl_asset)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        root.addWidget(self.progress)
        self.lbl_status = QLabel("")
        self.lbl_status.setVisible(False)
        root.addWidget(self.lbl_status)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.btn_release = QPushButton("打开发布页")
        self.btn_release.setObjectName("tool")
        self.btn_release.clicked.connect(self._open_release)
        self.btn_later = QPushButton("稍后")
        self.btn_later.clicked.connect(self.reject)
        self.btn_install = QPushButton("下载并安装")
        self.btn_install.setObjectName("primary")
        self.btn_install.setMinimumWidth(120)
        self.btn_install.clicked.connect(self._start_download)
        buttons.addWidget(self.btn_release)
        buttons.addStretch(1)
        buttons.addWidget(self.btn_later)
        buttons.addWidget(self.btn_install)
        root.addLayout(buttons)

        if not update.can_self_update():
            self.btn_install.setVisible(False)
            self.lbl_note.setText(
                "当前为源码运行，自动安装仅在 Windows 便携版中可用。"
                "请打开发布页下载最新便携版压缩包。"
            )

        _style_dialog(self, self.lbl_title, self.lbl_meta, self.lbl_note)
        self.lbl_asset.setStyleSheet(f"color:{theme.palette().text_secondary};font-size:9.5pt;")
        self.lbl_status.setStyleSheet(f"color:{theme.palette().text_secondary};")

    # ------------------------------------------------------------------ 操作
    def _open_release(self) -> None:
        QDesktopServices.openUrl(QUrl(self._info.html_url))

    def _start_download(self) -> None:
        if self._worker is not None:
            return
        self._temp_dir = tempfile.mkdtemp(prefix="engineerdiff-update-")
        self._worker = UpdateDownloadWorker(self._info, self._temp_dir, self)
        self._worker.progress.connect(self._on_progress)
        self._worker.ready.connect(self._on_ready)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._on_finished)
        self.btn_install.setEnabled(False)
        self.btn_later.setEnabled(False)
        self.btn_release.setEnabled(False)
        self.progress.setVisible(True)
        self.lbl_status.setVisible(True)
        self.lbl_status.setText("正在连接更新服务器…")
        self._worker.start()

    def _on_progress(self, percent: int, message: str) -> None:
        self.progress.setValue(max(0, min(100, percent)))
        self.lbl_status.setText(message)

    def _on_ready(self, staging: str) -> None:
        self.progress.setValue(100)
        self.lbl_status.setText("更新包已下载并通过 SHA-256 校验。")
        answer = QMessageBox.question(
            self,
            "安装更新",
            "更新包已下载并通过校验。\n\n现在退出 EngineerDiff 并自动完成更新吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self._cleanup_temp()
            self.btn_later.setEnabled(True)
            self.btn_release.setEnabled(True)
            self.btn_install.setEnabled(True)
            self.lbl_status.setText("已取消安装，可稍后重新下载。")
            return
        try:
            update.launch_installer(staging, Path(sys.executable))
        except update.UpdateError as exc:
            QMessageBox.critical(self, "无法安装更新", str(exc))
            self._cleanup_temp()
            self.btn_later.setEnabled(True)
            self.btn_release.setEnabled(True)
            self.btn_install.setEnabled(True)
            return
        self._handed_off = True
        self.lbl_status.setText("更新程序已启动，EngineerDiff 即将重启…")
        QTimer.singleShot(500, QApplication.instance().quit)

    def _on_failed(self, message: str) -> None:
        self.progress.setVisible(False)
        self.lbl_status.setVisible(False)
        self.btn_install.setEnabled(True)
        self.btn_later.setEnabled(True)
        self.btn_release.setEnabled(True)
        self._cleanup_temp()
        QMessageBox.warning(
            self,
            "更新失败",
            f"{message}\n\n也可以打开发布页手动下载便携版。",
        )

    def _on_finished(self) -> None:
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None

    def _cleanup_temp(self) -> None:
        if self._handed_off or not self._temp_dir:
            return
        shutil.rmtree(self._temp_dir, ignore_errors=True)
        self._temp_dir = ""

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(2500)
        self._cleanup_temp()
        super().closeEvent(event)


def check_updates_interactive(parent, button: QPushButton | None = None) -> None:
    """在后台检查更新，并用对话框展示结果；供设置/关于对话框复用。"""
    if getattr(parent, "_update_check_worker", None) is not None:
        return
    worker = UpdateCheckWorker(parent)
    parent._update_check_worker = worker
    if button is not None:
        button.setEnabled(False)
        button.setText("正在检查…")

    def restore_button() -> None:
        if button is not None:
            button.setEnabled(True)
            button.setText("检查更新…")

    def cleanup() -> None:
        restore_button()
        parent._update_check_worker = None
        worker.deleteLater()

    def on_found(info) -> None:
        restore_button()
        UpdateDialog(info, parent).exec()

    def on_up_to_date() -> None:
        restore_button()
        QMessageBox.information(
            parent,
            "检查更新",
            f"当前已是最新版本（v{version.__version__}）。",
        )

    def on_failed(message: str) -> None:
        restore_button()
        QMessageBox.warning(
            parent,
            "检查更新失败",
            f"{message}\n\n可手动打开发布页：\n{update.release_page()}",
        )

    worker.found.connect(on_found)
    worker.up_to_date.connect(on_up_to_date)
    worker.failed.connect(on_failed)
    worker.finished.connect(cleanup)
    worker.start()
