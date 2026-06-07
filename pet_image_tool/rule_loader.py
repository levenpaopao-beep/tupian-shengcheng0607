from __future__ import annotations

import re
from pathlib import Path

from .models import CategoryRule, RuleSet


class RuleLoader:
    def __init__(self) -> None:
        self._cache: dict[tuple[Path, Path], RuleSet] = {}

    def load(self, general_rules_path: Path, pipeline_rules_path: Path) -> RuleSet:
        cache_key = (general_rules_path.resolve(), pipeline_rules_path.resolve())
        if cache_key in self._cache:
            return self._cache[cache_key]

        general_text = general_rules_path.read_text(encoding="utf-8")
        pipeline_text = pipeline_rules_path.read_text(encoding="utf-8")

        dog_priority = self._parse_dog_priority(general_text)
        allowed_cat_breeds = self._parse_allowed_cat_breeds(general_text)
        category_rules = self._parse_category_rules(general_text)
        naming_pattern = self._parse_naming_pattern(pipeline_text)
        retry_limit = self._parse_retry_limit(pipeline_text)

        rules = RuleSet(
            naming_pattern=naming_pattern,
            retry_limit=retry_limit,
            dog_priority=dog_priority,
            allowed_cat_breeds=allowed_cat_breeds,
            category_rules=category_rules,
        )
        self._cache[cache_key] = rules
        return rules

    @staticmethod
    def _parse_dog_priority(text: str) -> list[str]:
        ordered = ["腊肠", "贵宾", "吉娃娃", "比熊", "雪纳瑞", "博美", "约克夏", "西高地", "法斗"]
        positions = [(text.find(breed), breed) for breed in ordered if text.find(breed) >= 0]
        positions.sort(key=lambda item: item[0])
        return [breed for _, breed in positions]

    @staticmethod
    def _parse_allowed_cat_breeds(text: str) -> list[str]:
        breeds: list[str] = []
        for breed in ["德文猫", "无毛猫"]:
            if breed in text:
                breeds.append(breed)
        return breeds

    def _parse_category_rules(self, text: str) -> dict[str, CategoryRule]:
        rules: dict[str, CategoryRule] = {}
        lines = [line.strip() for line in text.splitlines() if line.strip().startswith("|")]
        if len(lines) < 3:
            return rules
        for line in lines[2:]:
            parts = [part.strip() for part in line.strip("|").split("|")]
            if len(parts) < 9:
                continue
            category, subcategory, model_rule, scenes, light, elements, style, focus, constraints = parts[:9]
            scene_names = re.findall(r"场景\d+：([^<]+)", scenes)
            light_profiles = self._parse_numbered_cells(light)
            scene_elements = self._parse_numbered_cells(elements)
            preferred_breeds = self._parse_preferred_breeds(model_rule)
            banned_breeds = self._parse_banned_breeds(model_rule + constraints)
            rules[subcategory] = CategoryRule(
                category=category,
                subcategory=subcategory,
                preferred_breeds=preferred_breeds,
                banned_breeds=banned_breeds,
                scene_names=scene_names,
                constraints=constraints,
                light_profiles=light_profiles,
                scene_elements=scene_elements,
                visual_style=style,
                focus=focus,
            )
        return rules

    @staticmethod
    def _parse_numbered_cells(text: str) -> list[str]:
        cleaned = text.replace("<br>", "\n")
        matches = re.findall(r"(?:^|\n)\s*\d+[.．、]\s*([^\n]+)", cleaned)
        if matches:
            return [match.strip() for match in matches]
        return [item.strip() for item in cleaned.split("\n") if item.strip()]

    @staticmethod
    def _parse_preferred_breeds(model_rule: str) -> list[str]:
        ordered = ["腊肠", "贵宾", "吉娃娃", "比熊", "雪纳瑞", "博美", "约克夏", "西高地", "德文猫", "无毛猫", "法斗"]
        return [breed for breed in ordered if breed in model_rule and f"禁用{breed}" not in model_rule]

    @staticmethod
    def _parse_banned_breeds(text: str) -> list[str]:
        ordered = ["腊肠", "贵宾", "吉娃娃", "比熊", "雪纳瑞", "博美", "约克夏", "西高地", "德文猫", "无毛猫", "法斗", "猫咪"]
        return [breed for breed in ordered if f"禁用{breed}" in text or f"{breed}仅限半身" in text]

    @staticmethod
    def _parse_naming_pattern(text: str) -> str:
        match = re.search(r"命名格式：([A-Za-z0-9\-一-龥]+)", text)
        return match.group(1) if match else "yyyymmdd-ai模特生成"

    @staticmethod
    def _parse_retry_limit(text: str) -> int:
        match = re.search(r"重试(\d+)次", text)
        return int(match.group(1)) if match else 1
