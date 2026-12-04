from __future__ import annotations

import socket
import subprocess
import sys
import time
import os
from pathlib import Path

from .config import load_config, save_config
from .models import RenderSelection
from .service import PipelineService


def _prepare_macos_graphics_environment() -> None:
    if sys.platform != "darwin":
        return
    cache_root = Path.home() / "Library" / "Caches" / "PETCIRCLEImageSystem"
    profile_root = Path.home() / "Library" / "Application Support" / "PETCIRCLEImageSystem" / "WebEngineProfile"
    cache_root.mkdir(parents=True, exist_ok=True)
    profile_root.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("QT_WIDGETS_RHI", "0")
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    os.environ.setdefault("QSG_RHI_BACKEND", "software")
    os.environ.setdefault("XDG_CACHE_HOME", str(cache_root))
    chromium_flags = [
        f"--disk-cache-dir={cache_root / 'chromium'}",
        f"--user-data-dir={profile_root}",
        "--disable-gpu",
        "--disable-gpu-compositing",
        "--disable-features=Metal",
    ]
    existing_flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    merged_flags = " ".join(flag for flag in [existing_flags, *chromium_flags] if flag)
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = merged_flags


_prepare_macos_graphics_environment()

try:
    from PySide6.QtCore import QTimer, QUrl
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import (
        QApplication,
        QFileDialog,
        QFormLayout,
        QHBoxLayout,
        QLabel,
        QComboBox,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QPushButton,
        QPlainTextEdit,
        QVBoxLayout,
        QWidget,
    )
    from PySide6.QtWebEngineWidgets import QWebEngineView
except ImportError:  # pragma: no cover - dependency install may be pending on first setup
    QApplication = None
    QIcon = object
    QTimer = object
    QUrl = object
    QFileDialog = object
    QFormLayout = object
    QHBoxLayout = object
    QLabel = object
    QComboBox = object
    QLineEdit = object
    QMainWindow = object
    QMessageBox = object
    QPushButton = object
    QPlainTextEdit = object
    QWebEngineView = object
    QVBoxLayout = object
    QWidget = object


APP_TITLE = "PETCIRCLE 智能出图 20260619 版本"
APP_PORT = int(os.environ.get("PET_IMAGE_TOOL_APP_PORT", "8765"))


def _is_local_port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
        client.settimeout(0.25)
        return client.connect_ex(("127.0.0.1", port)) == 0


def build_render_selection(model_breed: str, scene_names: str) -> RenderSelection | None:
    breed = model_breed.strip()
    scenes = [scene.strip() for scene in scene_names.replace("，", ",").split(",") if scene.strip()]
    if not breed and not scenes:
        return None
    return RenderSelection(model_breed=breed, scene_names=scenes)


class NativeWebWindow(QMainWindow):  # pragma: no cover - requires desktop window runtime
    def __init__(self, config_path: Path, port: int = APP_PORT) -> None:
        if QApplication is None or QWebEngineView is object:
            raise RuntimeError("桌面端依赖未安装。请先安装 PySide6 后再启动 mac App。")
        super().__init__()
        self.config_path = config_path
        self.port = port
        self.project_root = config_path.resolve().parents[1]
        self.url = f"http://127.0.0.1:{self.port}/"
        self.server_process: subprocess.Popen[str] | None = None

        self.setWindowTitle(APP_TITLE)
        self.resize(1440, 920)
        self.setMinimumSize(1180, 760)
        self._set_app_icon()

        self.web_view = QWebEngineView(self)
        self.web_view.loadFinished.connect(self._handle_page_loaded)
        self._show_loading_page()
        self.setCentralWidget(self.web_view)

        self._ensure_local_service()
        self.keepalive_timer = QTimer(self)
        self.keepalive_timer.timeout.connect(self._ensure_local_service)
        self.keepalive_timer.start(3000)
        QTimer.singleShot(350, self._load_when_ready)

    def _show_loading_page(self) -> None:
        self.web_view.setHtml(
            """
            <html><body style="margin:0;background:#f5f7fb;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC',sans-serif;color:#111827">
              <main style="height:100vh;display:grid;place-items:center">
                <section style="text-align:center">
                  <img src="qrc:/qt-project.org/logos/pysidelogo.png" style="display:none" />
                  <h1 style="font-size:22px;margin:0 0 10px">PETCIRCLE宠物圈 智能生图系统</h1>
                  <p style="margin:0;color:#667085">正在启动本地服务...</p>
                </section>
              </main>
            </body></html>
            """
        )

    def _set_app_icon(self) -> None:
        icon_path = self.project_root / "pet_image_tool" / "web_static" / "petcircle-app-icon-256.png"
        if not icon_path.exists():
            return
        icon = QIcon(str(icon_path))
        self.setWindowIcon(icon)
        app = QApplication.instance()
        if app is not None:
            app.setWindowIcon(icon)

    def _ensure_local_service(self) -> None:
        if _is_local_port_open(self.port):
            return
        log_dir = self.project_root / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = (log_dir / f"native_mac_app_{self.port}.log").open("a", encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONPATH"] = _build_desktop_pythonpath(self.project_root, env.get("PYTHONPATH", ""))
        env["PYTHONUNBUFFERED"] = "1"
        if getattr(sys, "frozen", False):
            command = [
                sys.executable,
                "--web",
                "--config",
                str(self.config_path),
                "--web-host",
                "127.0.0.1",
                "--web-port",
                str(self.port),
            ]
        else:
            command = [
                sys.executable,
                "-S",
                "-m",
                "pet_image_tool",
                "--web",
                "--web-host",
                "127.0.0.1",
                "--web-port",
                str(self.port),
            ]
        self.server_process = subprocess.Popen(
            command,
            cwd=self.project_root,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
        )

    def _load_when_ready(self, attempts_left: int = 30) -> None:
        if _is_local_port_open(self.port):
            self.web_view.setUrl(QUrl(self.url))
            return
        if attempts_left <= 0:
            self.web_view.setHtml(
                "<h2 style='font-family:-apple-system;padding:32px'>本地服务启动失败</h2>"
                f"<p style='font-family:-apple-system;padding:0 32px'>请查看 logs/native_mac_app_{self.port}.log。</p>"
            )
            return
        time.sleep(0.1)
        QTimer.singleShot(250, lambda: self._load_when_ready(attempts_left - 1))

    def _handle_page_loaded(self, ok: bool) -> None:
        if ok or self.web_view.url().toString() != self.url:
            return
        self.web_view.setHtml(
            "<h2 style='font-family:-apple-system;padding:32px'>页面加载失败</h2>"
            "<p style='font-family:-apple-system;padding:0 32px'>本地服务已启动，但页面没有成功载入。请关闭 App 后重新打开。</p>"
        )

    def closeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if self.server_process is not None and self.server_process.poll() is None:
            self.server_process.terminate()
            try:
                self.server_process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.server_process.kill()
        super().closeEvent(event)


class MainWindow(QMainWindow):  # pragma: no cover - UI smoke requires PySide6 runtime
    def __init__(self, config_path: Path) -> None:
        if QApplication is None:
            raise RuntimeError("PySide6 is not installed. Install project dependencies before launching the desktop UI.")
        super().__init__()
        self.config_path = config_path
        self.service = PipelineService()
        self.setWindowTitle("宠物服装 AI 出图工具")
        self.resize(980, 720)
        self._build()
        if config_path.exists():
            self._load_from_disk()

    def _build(self) -> None:
        central = QWidget(self)
        layout = QVBoxLayout(central)

        self.fields: dict[str, QLineEdit] = {}
        self.combo_fields: dict[str, QComboBox] = {}
        form_layout = QFormLayout()
        for key, label in [
            ("general_rules_path", "规则文档 1"),
            ("pipeline_rules_path", "规则文档 2"),
            ("product_data_path", "产品表"),
            ("model_library_path", "模特库"),
            ("scene_library_path", "场景库"),
            ("workflow_template_path", "工作流模板"),
            ("prompt_template_path", "全局 Prompt 模板"),
            ("anchor_rules_path", "正反面锚定标准"),
            ("output_root", "输出目录"),
            ("log_root", "日志目录"),
            ("raw_input_root", "原始产品图目录"),
            ("prepared_root", "整理后输入根目录"),
            ("input_root", "本次 6 图目录"),
            ("batch_root", "批量产品根目录"),
            ("product_id", "产品 ID 或名称"),
        ]:
            row = QHBoxLayout()
            entry = QLineEdit()
            row.addWidget(entry)
            if key.endswith("_path") or key.endswith("_root"):
                button = QPushButton("选择")
                button.clicked.connect(lambda _checked=False, target=entry: self._choose_path(target))
                row.addWidget(button)
            wrapper = QWidget()
            wrapper.setLayout(row)
            form_layout.addRow(QLabel(label), wrapper)
            self.fields[key] = entry
        self.preset_fields: dict[str, QLineEdit] = {}
        for key, label in [
            ("scene_name", "新场景名称"),
            ("scene_category", "新场景分类"),
            ("scene_note", "新场景备注"),
            ("scene_default_model", "新场景默认模特"),
            ("scene_images", "新场景参考图"),
            ("delete_scene_name", "删除场景名称"),
            ("model_name", "新模特名称"),
            ("model_species", "新模特物种 dog/cat"),
            ("model_breed", "新模特品种"),
            ("model_note", "新模特备注"),
            ("model_image", "新模特参考图"),
            ("delete_model_name", "删除模特名称"),
        ]:
            row = QHBoxLayout()
            entry = QLineEdit()
            if key == "model_species":
                entry.setText("dog")
            row.addWidget(entry)
            if key == "scene_images":
                button = QPushButton("选择图片")
                button.clicked.connect(lambda _checked=False, target=entry: self._choose_files(target))
                row.addWidget(button)
            if key == "model_image":
                button = QPushButton("选择图片")
                button.clicked.connect(lambda _checked=False, target=entry: self._choose_file(target))
                row.addWidget(button)
            wrapper = QWidget()
            wrapper.setLayout(row)
            form_layout.addRow(QLabel(label), wrapper)
            self.preset_fields[key] = entry
        for key, label in [
            ("manual_model_breed", "手动模特品种"),
            ("manual_scene_names", "手动场景名称"),
        ]:
            combo = QComboBox()
            combo.setEditable(True)
            form_layout.addRow(QLabel(label), combo)
            self.combo_fields[key] = combo
        layout.addLayout(form_layout)

        controls = QHBoxLayout()
        self.save_button = QPushButton("保存配置")
        self.save_button.clicked.connect(self._save_to_disk)
        controls.addWidget(self.save_button)
        self.init_button = QPushButton("初始化工作区")
        self.init_button.clicked.connect(self._init_workspace)
        controls.addWidget(self.init_button)
        self.preview_button = QPushButton("预检任务")
        self.preview_button.clicked.connect(self._preview_jobs)
        controls.addWidget(self.preview_button)
        self.refresh_options_button = QPushButton("刷新选项")
        self.refresh_options_button.clicked.connect(self._refresh_selection_options)
        controls.addWidget(self.refresh_options_button)
        self.create_scene_button = QPushButton("新建场景")
        self.create_scene_button.clicked.connect(self._create_scene_preset)
        controls.addWidget(self.create_scene_button)
        self.delete_scene_button = QPushButton("删除场景")
        self.delete_scene_button.clicked.connect(self._delete_scene_preset)
        controls.addWidget(self.delete_scene_button)
        self.create_model_button = QPushButton("新建模特")
        self.create_model_button.clicked.connect(self._create_model_preset)
        controls.addWidget(self.create_model_button)
        self.delete_model_button = QPushButton("删除模特")
        self.delete_model_button.clicked.connect(self._delete_model_preset)
        controls.addWidget(self.delete_model_button)
        self.run_button = QPushButton("执行出图")
        self.run_button.clicked.connect(self._run_jobs)
        controls.addWidget(self.run_button)
        self.prepare_button = QPushButton("整理原图")
        self.prepare_button.clicked.connect(self._prepare_inputs)
        controls.addWidget(self.prepare_button)
        self.batch_run_button = QPushButton("批量执行")
        self.batch_run_button.clicked.connect(self._run_batch_jobs)
        controls.addWidget(self.batch_run_button)
        layout.addLayout(controls)

        self.status_box = QPlainTextEdit()
        self.status_box.setReadOnly(True)
        layout.addWidget(self.status_box)
        self.setCentralWidget(central)

    def _choose_path(self, target: QLineEdit) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择目录")
        if path:
            target.setText(path)

    def _choose_file(self, target: QLineEdit) -> None:
        path, _selected_filter = QFileDialog.getOpenFileName(self, "选择图片", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if path:
            target.setText(path)

    def _choose_files(self, target: QLineEdit) -> None:
        paths, _selected_filter = QFileDialog.getOpenFileNames(self, "选择图片", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if paths:
            target.setText(";".join(paths))

    def _load_from_disk(self) -> None:
        config = load_config(self.config_path)
        self.fields["general_rules_path"].setText(str(config.general_rules_path))
        self.fields["pipeline_rules_path"].setText(str(config.pipeline_rules_path))
        self.fields["product_data_path"].setText(str(config.product_data_path))
        self.fields["model_library_path"].setText(str(config.model_library_path))
        self.fields["scene_library_path"].setText(str(config.scene_library_path))
        self.fields["workflow_template_path"].setText(str(config.workflow_template_path))
        if config.prompt_template_path is not None:
            self.fields["prompt_template_path"].setText(str(config.prompt_template_path))
        if config.anchor_rules_path is not None:
            self.fields["anchor_rules_path"].setText(str(config.anchor_rules_path))
        self.fields["output_root"].setText(str(config.output_root))
        self.fields["log_root"].setText(str(config.log_root))

    def _save_to_disk(self) -> None:
        config = self._build_config()
        save_config(self.config_path, config)
        self._append_status(f"已保存配置到 {self.config_path}")

    def _init_workspace(self) -> None:
        try:
            result = self.service.bootstrap_workspace(self.config_path.parent.parent, self.config_path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "初始化失败", str(exc))
            self._append_status(f"初始化失败: {exc}")
            return
        self._append_status(f"初始化完成: 新建 {len(result.created_paths)} 项")
        for path in result.created_paths:
            self._append_status(f"- {path}")

    def _preview_jobs(self) -> None:
        config = self._build_config()
        report = self.service.preflight(
            config,
            Path(self.fields["input_root"].text()),
            self.fields["product_id"].text(),
            selection=self._build_selection(),
        )
        self._append_status(self.service.format_preflight_report(report))

    def _refresh_selection_options(self) -> None:
        try:
            config = self._build_config()
            options = self.service.list_selection_options(config, Path(self.fields["input_root"].text()))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "刷新失败", str(exc))
            self._append_status(f"刷新选项失败: {exc}")
            return
        self._set_combo_items("manual_model_breed", options.model_breeds)
        self._set_combo_items("manual_scene_names", options.scenes)
        self._append_status(f"已刷新选项: 模特 {len(options.model_breeds)} 个, 场景 {len(options.scenes)} 个")

    def _create_scene_preset(self) -> None:
        try:
            config = self._build_config()
            image_paths = [Path(path) for path in self.preset_fields["scene_images"].text().split(";") if path.strip()]
            preset = self.service.create_scene_preset(
                config,
                scene_name=self.preset_fields["scene_name"].text(),
                category=self.preset_fields["scene_category"].text(),
                note=self.preset_fields["scene_note"].text(),
                image_paths=image_paths,
                default_model_breed=self.preset_fields["scene_default_model"].text().strip(),
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "新建场景失败", str(exc))
            self._append_status(f"新建场景失败: {exc}")
            return
        self._append_status(f"已新建场景: {preset.scene_id}")
        self._append_status(f"场景 Prompt: {preset.positive_prompt}")
        self._refresh_selection_options()

    def _delete_scene_preset(self) -> None:
        try:
            config = self._build_config()
            scene_name = self.preset_fields["delete_scene_name"].text().strip()
            deleted = self.service.delete_scene_preset(config, scene_name)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "删除场景失败", str(exc))
            self._append_status(f"删除场景失败: {exc}")
            return
        self._append_status(f"删除场景: {scene_name} -> {deleted}")
        self._refresh_selection_options()

    def _create_model_preset(self) -> None:
        try:
            config = self._build_config()
            preset = self.service.create_model_preset(
                config,
                model_name=self.preset_fields["model_name"].text(),
                species=self.preset_fields["model_species"].text(),
                breed=self.preset_fields["model_breed"].text(),
                note=self.preset_fields["model_note"].text(),
                reference_image=Path(self.preset_fields["model_image"].text()),
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "新建模特失败", str(exc))
            self._append_status(f"新建模特失败: {exc}")
            return
        self._append_status(f"已新建模特: {preset.model_id}")
        self._append_status(f"模特 Prompt: {preset.positive_prompt}")
        self._refresh_selection_options()

    def _delete_model_preset(self) -> None:
        try:
            config = self._build_config()
            model_name = self.preset_fields["delete_model_name"].text().strip()
            deleted = self.service.delete_model_preset(config, model_name)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "删除模特失败", str(exc))
            self._append_status(f"删除模特失败: {exc}")
            return
        self._append_status(f"删除模特: {model_name} -> {deleted}")
        self._refresh_selection_options()

    def _run_jobs(self) -> None:
        try:
            config = self._build_config()
            summary = self.service.run(
                config,
                Path(self.fields["input_root"].text()),
                self.fields["product_id"].text(),
                selection=self._build_selection(),
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "执行失败", str(exc))
            self._append_status(f"执行失败: {exc}")
            return
        self._append_status(f"执行完成: 成功 {summary.succeeded} / 失败 {summary.failed}")
        self._append_status(f"日志: {summary.log_path}")

    def _run_batch_jobs(self) -> None:
        try:
            config = self._build_config()
            summary = self.service.run_batch(
                config,
                Path(self.fields["batch_root"].text()),
                selection=self._build_selection(),
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "批量执行失败", str(exc))
            self._append_status(f"批量执行失败: {exc}")
            return
        self._append_status(self.service.format_batch_summary(summary))

    def _prepare_inputs(self) -> None:
        try:
            bundle = self.service.prepare_inputs(
                Path(self.fields["raw_input_root"].text()),
                Path(self.fields["prepared_root"].text()),
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "整理原图失败", str(exc))
            self._append_status(f"整理原图失败: {exc}")
            return
        self.fields["input_root"].setText(str(bundle.input_root))
        self.fields["product_id"].setText(bundle.product_name)
        self._append_status(f"已整理: {bundle.product_name} -> {bundle.input_root}")

    def _build_config(self):
        from .models import AppConfig

        return AppConfig(
            general_rules_path=Path(self.fields["general_rules_path"].text()),
            pipeline_rules_path=Path(self.fields["pipeline_rules_path"].text()),
            product_data_path=Path(self.fields["product_data_path"].text()),
            model_library_path=Path(self.fields["model_library_path"].text()),
            scene_library_path=Path(self.fields["scene_library_path"].text()),
            output_root=Path(self.fields["output_root"].text()),
            log_root=Path(self.fields["log_root"].text()),
            workflow_template_path=Path(self.fields["workflow_template_path"].text()),
            prompt_template_path=Path(self.fields["prompt_template_path"].text()),
            anchor_rules_path=Path(self.fields["anchor_rules_path"].text()),
        )

    def _build_selection(self) -> RenderSelection | None:
        return build_render_selection(
            self.combo_fields["manual_model_breed"].currentText(),
            self.combo_fields["manual_scene_names"].currentText(),
        )

    def _set_combo_items(self, key: str, values: list[str]) -> None:
        combo = self.combo_fields[key]
        current = combo.currentText()
        combo.clear()
        combo.addItem("")
        combo.addItems(values)
        if current:
            index = combo.findText(current)
            if index >= 0:
                combo.setCurrentIndex(index)
            else:
                combo.setEditText(current)

    def _append_status(self, text: str) -> None:
        self.status_box.appendPlainText(text)


def launch_app(config_path: Path) -> None:  # pragma: no cover
    if QApplication is None:
        raise RuntimeError("桌面端依赖未安装。请先安装 PySide6 后再启动 mac App。")
    app = QApplication([])
    app.setApplicationName(APP_TITLE)
    app.setOrganizationName("PETCIRCLE宠物圈")
    window = NativeWebWindow(config_path)
    window.show()
    app.exec()


def _build_desktop_pythonpath(project_root: Path, existing: str = "") -> str:
    paths = [str(project_root)]
    lib_root = project_root / ".venv" / "lib"
    if lib_root.exists():
        paths.extend(str(path) for path in sorted(lib_root.glob("python*/site-packages")) if path.exists())
    if existing:
        paths.append(existing)
    return ":".join(paths)
