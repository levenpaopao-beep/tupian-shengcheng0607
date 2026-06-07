from __future__ import annotations

from pathlib import Path

from .comfyui import check_comfyui_endpoint, switch_workflow_template
from .config import load_config, save_config
from .service import PipelineService

try:
    from PySide6.QtWidgets import (
        QApplication,
        QFileDialog,
        QFormLayout,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QPushButton,
        QPlainTextEdit,
        QVBoxLayout,
        QWidget,
    )
except ImportError:  # pragma: no cover - dependency install may be pending on first setup
    QApplication = None
    QFileDialog = object
    QFormLayout = object
    QHBoxLayout = object
    QLabel = object
    QLineEdit = object
    QMainWindow = object
    QMessageBox = object
    QPushButton = object
    QPlainTextEdit = object
    QVBoxLayout = object
    QWidget = object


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
        form_layout = QFormLayout()
        for key, label in [
            ("general_rules_path", "规则文档 1"),
            ("pipeline_rules_path", "规则文档 2"),
            ("product_data_path", "产品表"),
            ("model_library_path", "模特库"),
            ("scene_library_path", "场景库"),
            ("workflow_template_path", "工作流模板"),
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
        layout.addLayout(form_layout)

        controls = QHBoxLayout()
        self.save_button = QPushButton("保存配置")
        self.save_button.clicked.connect(self._save_to_disk)
        controls.addWidget(self.save_button)
        self.init_button = QPushButton("初始化工作区")
        self.init_button.clicked.connect(self._init_workspace)
        controls.addWidget(self.init_button)
        self.check_comfy_button = QPushButton("检测 ComfyUI")
        self.check_comfy_button.clicked.connect(self._check_comfyui)
        controls.addWidget(self.check_comfy_button)
        self.use_starter_button = QPushButton("切到 Starter 工作流")
        self.use_starter_button.clicked.connect(self._use_starter_workflow)
        controls.addWidget(self.use_starter_button)
        self.preview_button = QPushButton("预检任务")
        self.preview_button.clicked.connect(self._preview_jobs)
        controls.addWidget(self.preview_button)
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

    def _load_from_disk(self) -> None:
        config = load_config(self.config_path)
        self.fields["general_rules_path"].setText(str(config.general_rules_path))
        self.fields["pipeline_rules_path"].setText(str(config.pipeline_rules_path))
        self.fields["product_data_path"].setText(str(config.product_data_path))
        self.fields["model_library_path"].setText(str(config.model_library_path))
        self.fields["scene_library_path"].setText(str(config.scene_library_path))
        self.fields["workflow_template_path"].setText(str(config.workflow_template_path))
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

    def _check_comfyui(self) -> None:
        try:
            config = self._build_config()
            workflow_path = config.workflow_template_path
            endpoint = "http://127.0.0.1:8188"
            if workflow_path.exists():
                import json

                payload = json.loads(workflow_path.read_text(encoding="utf-8"))
                endpoint = payload.get("endpoint", endpoint).rsplit("/prompt", 1)[0]
            result = check_comfyui_endpoint(endpoint)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "检测失败", str(exc))
            self._append_status(f"检测 ComfyUI 失败: {exc}")
            return
        self._append_status(f"ComfyUI 检测: ok={result.ok} endpoint={result.endpoint} message={result.message}")

    def _use_starter_workflow(self) -> None:
        try:
            starter_path = self.config_path.parent.parent / "workflows" / "comfyui_starter_pet_scene.json"
            switch_workflow_template(self.config_path, starter_path)
            self._load_from_disk()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "切换失败", str(exc))
            self._append_status(f"切换 Starter 工作流失败: {exc}")
            return
        self._append_status(f"已切换到 Starter 工作流: {starter_path}")

    def _preview_jobs(self) -> None:
        config = self._build_config()
        jobs = self.service.plan_jobs(config, Path(self.fields["input_root"].text()), self.fields["product_id"].text())
        self._append_status(f"预检完成，共 {len(jobs)} 个任务")
        for job in jobs:
            self._append_status(f"- {job.scene_id} -> {job.model_breed} -> {job.output_path}")

    def _run_jobs(self) -> None:
        try:
            config = self._build_config()
            summary = self.service.run(config, Path(self.fields["input_root"].text()), self.fields["product_id"].text())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "执行失败", str(exc))
            self._append_status(f"执行失败: {exc}")
            return
        self._append_status(f"执行完成: 成功 {summary.succeeded} / 失败 {summary.failed}")
        self._append_status(f"日志: {summary.log_path}")

    def _run_batch_jobs(self) -> None:
        try:
            config = self._build_config()
            summary = self.service.run_batch(config, Path(self.fields["batch_root"].text()))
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
        )

    def _append_status(self, text: str) -> None:
        self.status_box.appendPlainText(text)


def launch_app(config_path: Path) -> None:  # pragma: no cover
    if QApplication is None:
        raise RuntimeError("PySide6 is not installed. Install project dependencies before launching the desktop UI.")
    app = QApplication([])
    window = MainWindow(config_path)
    window.show()
    app.exec()
