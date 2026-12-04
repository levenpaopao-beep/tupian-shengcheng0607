from __future__ import annotations

from .models import ProductRecord, RuleSet, ValidationResult


WEB_UI_RESTART_HINT = "如果 Web UI 仍报旧错误，请双击项目根目录的“重启 Web UI.command”重启服务后再继续。"


class ComplianceValidator:
    def validate(
        self,
        product: ProductRecord,
        rules: RuleSet,
        chosen_species: str,
        chosen_breed: str,
        scene_name: str,
        validate_scene: bool = True,
    ) -> ValidationResult:
        reasons: list[str] = []
        category_rule = rules.category_rules.get(product.subcategory)
        if category_rule is None:
            reasons.append(f"未找到品类规则: {product.subcategory}。{WEB_UI_RESTART_HINT}")
            return ValidationResult(passed=False, reasons=reasons)

        if chosen_breed in category_rule.banned_breeds:
            reasons.append(f"{chosen_breed} 不允许用于 {product.subcategory}")

        if product.subcategory == "四角连体/背带裤" and chosen_breed in {"法斗", "腊肠", "德文猫", "无毛猫"}:
            reasons.append(f"{chosen_breed} 被四角连体规则拦截")

        if chosen_species == "cat" and "四脚" in category_rule.constraints:
            reasons.append("猫咪不可生成四脚服饰")

        if validate_scene and scene_name not in category_rule.scene_names:
            reasons.append(f"场景不匹配: {scene_name}")

        return ValidationResult(passed=not reasons, reasons=reasons)
