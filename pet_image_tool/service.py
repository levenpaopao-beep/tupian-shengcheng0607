from __future__ import annotations

from pathlib import Path

from .asset_registry import AssetRegistry
from .batch import discover_product_inputs
from .bootstrap import bootstrap_workspace
from .models import AppConfig, BatchProductRunSummary, BatchRunSummary, ProductBatchItemSummary
from .planner import JobPlanner
from .prepare import PreparedInputBundle, prepare_product_folder
from .product_catalog import ProductCatalog
from .rule_loader import RuleLoader
from .run_manager import RunManager
from .workflow import WorkflowAdapter


class PipelineService:
    def __init__(self) -> None:
        self.rule_loader = RuleLoader()
        self.catalog = ProductCatalog()
        self.registry = AssetRegistry()
        self.planner = JobPlanner()
        self.run_manager = RunManager()

    def preload(self, config: AppConfig, input_root: Path):
        rules = self.rule_loader.load(config.general_rules_path, config.pipeline_rules_path)
        assets = self.registry.build_index(config.model_library_path, config.scene_library_path, input_root)
        return rules, assets

    def plan_jobs(self, config: AppConfig, input_root: Path, product_ref: str):
        rules, assets = self.preload(config, input_root)
        product = self.resolve_product(config, product_ref)
        return self.planner.plan(product, rules, assets, config.output_root)

    def run(self, config: AppConfig, input_root: Path, product_ref: str, adapter: WorkflowAdapter | None = None) -> BatchRunSummary:
        jobs = self.plan_jobs(config, input_root, product_ref)
        return self.run_manager.run_batch(jobs, adapter or WorkflowAdapter(), config.workflow_template_path, config.log_root)

    def resolve_product(self, config: AppConfig, product_ref: str):
        try:
            return self.catalog.get(config.product_data_path, product_ref)
        except KeyError:
            return self.catalog.find_by_name(config.product_data_path, product_ref)

    def prepare_inputs(self, raw_product_dir: Path, prepared_root: Path) -> PreparedInputBundle:
        return prepare_product_folder(raw_product_dir, prepared_root)

    def bootstrap_workspace(self, project_root: Path, config_path: Path):
        return bootstrap_workspace(project_root, config_path)

    def run_batch(self, config: AppConfig, batch_root: Path, adapter: WorkflowAdapter | None = None) -> BatchProductRunSummary:
        item_summaries: list[ProductBatchItemSummary] = []
        for bundle in discover_product_inputs(batch_root):
            try:
                summary = self.run(config, bundle.input_root, bundle.product_name, adapter=adapter)
                item_summaries.append(
                    ProductBatchItemSummary(
                        product_name=bundle.product_name,
                        input_root=bundle.input_root,
                        job_summary=summary,
                    )
                )
            except Exception as exc:  # noqa: BLE001
                item_summaries.append(
                    ProductBatchItemSummary(
                        product_name=bundle.product_name,
                        input_root=bundle.input_root,
                        error_message=str(exc),
                    )
                )
        products_total = len(item_summaries)
        products_succeeded = sum(1 for item in item_summaries if item.job_summary is not None and not item.error_message)
        products_failed = products_total - products_succeeded
        return BatchProductRunSummary(
            products_total=products_total,
            products_succeeded=products_succeeded,
            products_failed=products_failed,
            item_summaries=item_summaries,
        )

    @staticmethod
    def format_batch_summary(summary: BatchProductRunSummary) -> str:
        lines = [
            f"批量完成: 产品 {summary.products_succeeded}/{summary.products_total} 成功, 失败 {summary.products_failed}",
        ]
        for item in summary.item_summaries:
            if item.job_summary is not None:
                lines.append(
                    f"- {item.product_name}: 任务 {item.job_summary.succeeded}/{item.job_summary.total} 成功, 失败 {item.job_summary.failed}"
                )
            else:
                lines.append(f"- {item.product_name}: 失败 - {item.error_message}")
        return "\n".join(lines)
