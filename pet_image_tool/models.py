from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class AppConfig:
    general_rules_path: Path
    pipeline_rules_path: Path
    product_data_path: Path
    model_library_path: Path
    scene_library_path: Path
    output_root: Path
    log_root: Path
    workflow_template_path: Path


@dataclass(slots=True)
class CategoryRule:
    category: str
    subcategory: str
    preferred_breeds: list[str]
    banned_breeds: list[str]
    scene_names: list[str]
    constraints: str
    light_profiles: list[str] = field(default_factory=list)
    scene_elements: list[str] = field(default_factory=list)
    visual_style: str = ""
    focus: str = ""


@dataclass(slots=True)
class RuleSet:
    naming_pattern: str
    retry_limit: int
    dog_priority: list[str]
    allowed_cat_breeds: list[str]
    category_rules: dict[str, CategoryRule]


@dataclass(slots=True)
class ProductRecord:
    product_id: str
    product_name: str
    category: str
    subcategory: str
    style: str
    festival: str = ""
    raw_category: str = ""


@dataclass(slots=True)
class ModelAsset:
    model_id: str
    species: str
    breed: str
    label: str
    root: Path
    reference_image: Path


@dataclass(slots=True)
class SceneAsset:
    scene_id: str
    label: str
    root: Path
    background_image: Path


@dataclass(slots=True)
class AssetIndex:
    models_by_breed: dict[str, list[ModelAsset]]
    scenes_by_name: dict[str, SceneAsset]
    input_images: dict[str, Path]


@dataclass(slots=True)
class ValidationResult:
    passed: bool
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class RenderJob:
    job_id: str
    product_id: str
    product_name: str
    category: str
    subcategory: str
    scene_id: str
    model_id: str
    model_species: str
    model_breed: str
    view: str
    input_images: dict[str, Path]
    locked_params: dict[str, str]
    output_path: Path


@dataclass(slots=True)
class RenderResult:
    status: str
    output_files: list[Path]
    error_code: str = ""
    error_message: str = ""


@dataclass(slots=True)
class BatchRunSummary:
    total: int
    succeeded: int
    failed: int
    log_path: Path


@dataclass(slots=True)
class ProductBatchItemSummary:
    product_name: str
    input_root: Path
    job_summary: BatchRunSummary | None = None
    error_message: str = ""


@dataclass(slots=True)
class BatchProductRunSummary:
    products_total: int
    products_succeeded: int
    products_failed: int
    item_summaries: list[ProductBatchItemSummary]
