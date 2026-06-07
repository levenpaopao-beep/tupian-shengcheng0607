from __future__ import annotations

from pathlib import Path

from .comfyui import check_comfyui_endpoint, switch_workflow_template
from .config import load_config, save_config
from .models import RenderSelection
from .service import PipelineService

try:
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
except ImportError:  # pragma: no cover - dependency install may be pending on first setup
    QApplication = None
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
    QVBoxLayout = object
    QWidget = object


def build_render_selection(model_breed: str, scene_names: str) -> RenderSelection | None:
    breed = model_breed.strip()
    scenes = [scene.strip() for scene in scene_names.replace("，", ",").split(",") if scene.strip()]
    if not breed and not scenes:
        return None
    return RenderSelection(model_breed=breed, scene_names=scenes)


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
        self.check_comfy_button = QPushButton("检测 ComfyUI")
        self.check_comfy_button.clicked.connect(self._check_comfyui)
        controls.addWidget(self.check_comfy_button)
        self.use_starter_button = QPushButton("切到 Starter 工作流")
        self.use_starter_button.clicked.connect(self._use_starter_workflow)
        controls.addWidget(self.use_starter_button)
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
        raise RuntimeError("PySide6 is not installed. Install project dependencies before launching the desktop UI.")
    app = QApplication([])
    window = MainWindow(config_path)
    window.show()
    app.exec()
