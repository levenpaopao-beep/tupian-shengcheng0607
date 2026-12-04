from __future__ import annotations

import csv
from pathlib import Path
import re

from .models import ProductRecord


class ProductCatalog:
    def __init__(self) -> None:
        self._cache: dict[Path, dict[str, ProductRecord]] = {}

    def get(self, product_data_path: Path, product_id: str) -> ProductRecord:
        records = self._load(product_data_path)
        if product_id not in records:
            raise KeyError(f"Product not found: {product_id}")
        return records[product_id]

    def find_by_name(self, product_data_path: Path, product_name: str) -> ProductRecord:
        normalized_target = self._normalize_name(product_name)
        matches = [
            record
            for record in self._load(product_data_path).values()
            if self._normalize_name(record.product_name) == normalized_target
        ]
        if not matches:
            raise KeyError(f"Product name not found: {product_name}")
        product_ids = {record.product_id for record in matches}
        if len(product_ids) > 1:
            raise ValueError(f"Product name matched multiple product IDs: {product_name} -> {sorted(product_ids)}")
        return matches[0]

    def from_folder_name(self, product_name: str) -> ProductRecord:
        name = str(product_name).strip()
        category = self._infer_category(name, "")
        return ProductRecord(
            product_id=name,
            product_name=name,
            category=category,
            subcategory=self._infer_subcategory(name, category),
            style=self._infer_style(category),
        )

    def _load(self, product_data_path: Path) -> dict[str, ProductRecord]:
        path = product_data_path.resolve()
        if path in self._cache:
            return self._cache[path]
        records: dict[str, ProductRecord] = {}
        if path.suffix.lower() != ".csv":
            raise ValueError("Current implementation supports CSV product catalogs for the first release.")
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                product_id = self._first_value(row, ["product_id", "货品编码"]).strip()
                product_name = self._first_value(row, ["product_name", "货品名称"]).strip()
                raw_category = self._first_value(row, ["货品分类", "category"], default="").strip()
                category = self._first_value(row, ["category"], default="").strip() or self._infer_category(product_name, raw_category)
                subcategory = self._normalize_subcategory(
                    self._first_value(row, ["subcategory"], default="").strip(),
                    product_name,
                    category,
                )
                style = self._first_value(row, ["style", "画面风格"], default="").strip() or self._infer_style(category)
                record = ProductRecord(
                    product_id=product_id,
                    product_name=product_name,
                    category=category,
                    subcategory=subcategory,
                    style=style,
                    festival=self._first_value(row, ["festival", "商品标签"], default="").strip(),
                    raw_category=raw_category,
                )
                if product_id in records:
                    existing = records[product_id]
                    if self._normalize_name(existing.product_name) != self._normalize_name(record.product_name):
                        raise ValueError(f"Duplicate product_id mapped to different names: {product_id}")
                    continue
                records[product_id] = record
        self._cache[path] = records
        return records

    @staticmethod
    def _first_value(row: dict[str, str], keys: list[str], default: str = "") -> str:
        for key in keys:
            if key in row and row[key] is not None:
                return row[key]
        return default

    @staticmethod
    def _normalize_name(name: str) -> str:
        return re.sub(r"\s+", "", name).strip()

    @staticmethod
    def _infer_category(product_name: str, raw_category: str) -> str:
        if "背心" in product_name:
            return "外套系列"
        if ProductCatalog._is_half_body_top(product_name) or ProductCatalog._is_hoodie(product_name) or ProductCatalog._is_round_neck(product_name):
            return "春夏休闲上衣"
        if raw_category:
            return raw_category.split("/")[0]
        return "未分类"

    @staticmethod
    def _infer_style(category: str) -> str:
        if category == "外套系列":
            return "潮流叠穿"
        if category == "春夏休闲上衣":
            return "清新居家"
        return "标准电商"

    @staticmethod
    def _infer_subcategory(product_name: str, category: str) -> str:
        if "背心" in product_name:
            return "马甲"
        if ProductCatalog._is_hoodie(product_name):
            return "春夏卫衣/带帽卫衣"
        if ProductCatalog._is_round_neck(product_name):
            return "圆领衫"
        if ProductCatalog._is_half_body_top(product_name):
            return "春夏T恤"
        if category == "外套系列":
            return "马甲"
        return product_name

    @staticmethod
    def _normalize_subcategory(subcategory: str, product_name: str, category: str) -> str:
        if not subcategory:
            return ProductCatalog._infer_subcategory(product_name, category)
        if ProductCatalog._is_hoodie(subcategory):
            return "春夏卫衣/带帽卫衣"
        if ProductCatalog._is_round_neck(subcategory):
            return "圆领衫"
        if subcategory == product_name:
            return ProductCatalog._infer_subcategory(product_name, category)
        return subcategory

    @staticmethod
    def _is_half_body_top(product_name: str) -> bool:
        return any(token in product_name for token in ["T恤", "打底衫", "打底", "衬衫", "上衣"])

    @staticmethod
    def _is_hoodie(product_name: str) -> bool:
        return any(token in product_name for token in ["卫衣", "帽衫", "连帽"])

    @staticmethod
    def _is_round_neck(product_name: str) -> bool:
        return "圆领衫" in product_name
