from __future__ import annotations

from pathlib import Path


SUBJECT_PROMPTS = {
    "product": [
        "pet clothes displayed on a mannequin",
        "dog clothes on a display stand without a dog",
        "flat product photo of pet clothing without an animal face",
        "pet apparel reference image on hanger or display form",
    ],
    "model": [
        "a dog wearing pet clothes",
        "a pet model dog wearing clothes",
        "real pet model wearing the garment with head or body visible",
        "dog or cat modeling pet apparel",
    ],
}

VIEW_PROMPTS = {
    "product": {
        "front": [
            "front view of pet clothes on a mannequin, chest side visible, no leash ring visible",
            "front view of a dog vest on a mannequin",
            "inside or chest side of pet clothing, belly panel, front opening, collar front visible",
        ],
        "side": [
            "side view of pet clothes on a mannequin",
            "profile view of pet clothes on a mannequin",
            "side seam view of pet clothing, sleeve opening, hem transition and side length visible",
        ],
        "back": [
            "back view of pet clothes on a mannequin, back side visible, leash ring visible",
            "rear view of pet clothes on a mannequin",
            "outer back side of pet clothing, main print, D ring, leash hole or back decoration visible",
        ],
    },
    "model": {
        "front": [
            "front view of a dog wearing clothes, face looking at the camera",
            "dog facing camera wearing clothes",
        ],
        "side": [
            "side view of a dog wearing clothes, one side of face visible",
            "dog profile wearing clothes",
        ],
        "back": [
            "back view of a dog wearing clothes, face not visible, showing the back",
            "dog showing its back wearing clothes",
        ],
    },
}

ANCHOR_FEATURE_PROMPTS = {
    "front_closure": [
        "visible front buttons on pet clothing",
        "front chest button placket or front opening on dog apparel",
        "complete front closure details on pet clothes",
    ],
    "back_graphic": [
        "large complete back print graphic on pet clothing",
        "full back decoration or printed pattern on dog apparel",
        "outer back panel artwork visible on pet clothes",
    ],
    "side_profile": [
        "side profile of pet clothing with side seam and sleeve opening visible",
        "side view clothing silhouette and hem transition",
        "one side of the garment is visible",
    ],
    "back_hardware": [
        "leash D ring, leash hole, bow or back hardware on pet clothing",
        "back accessory details on dog apparel",
    ],
}


class CLIPViewClassifier:
    def __init__(self) -> None:
        self._pipeline = None

    def classify_bundle(self, images: list[Path]) -> dict:
        report: dict[str, dict] = {}
        for image in images:
            subject_scores = self._classify(image, SUBJECT_PROMPTS)
            subject = max(subject_scores, key=subject_scores.get)
            view_scores = self._classify(image, VIEW_PROMPTS[subject])
            view = max(view_scores, key=view_scores.get)
            feature_scores = self._classify(image, ANCHOR_FEATURE_PROMPTS)
            report[str(image)] = {
                "subject": subject,
                "view": view,
                "score": round(view_scores[view], 4),
                "subject_score": round(subject_scores[subject], 4),
                "subject_scores": {key: round(value, 4) for key, value in subject_scores.items()},
                "view_scores": {key: round(value, 4) for key, value in view_scores.items()},
                "feature_scores": {key: round(value, 4) for key, value in feature_scores.items()},
                "decision_source": "clip_zero_shot",
            }
        return {"subjects": report}

    def _classify(self, image: Path, prompt_map: dict[str, list[str]]) -> dict[str, float]:
        classifier = self._get_pipeline()
        candidate_labels: list[str] = []
        label_map: dict[str, str] = {}
        for canonical, prompts in prompt_map.items():
            for prompt in prompts:
                candidate_labels.append(prompt)
                label_map[prompt] = canonical

        raw = classifier(str(image), candidate_labels=candidate_labels)
        if isinstance(raw, dict):
            raw = [raw]

        scores: dict[str, float] = {canonical: 0.0 for canonical in prompt_map}
        for item in raw:
            label = item["label"]
            canonical = label_map[label]
            scores[canonical] = max(scores[canonical], float(item["score"]))
        return scores

    def _get_pipeline(self):
        if self._pipeline is None:
            try:
                from transformers import pipeline
            except ImportError as exc:  # pragma: no cover - exercised only without optional dependency
                raise RuntimeError(
                    "视觉识别依赖未安装：缺少 transformers/torch。请使用已安装完整依赖的项目环境，或先用手动映射整理正反面。"
                ) from exc
            self._pipeline = pipeline(
                task="zero-shot-image-classification",
                model="openai/clip-vit-base-patch32",
            )
        return self._pipeline
