from __future__ import annotations

from pathlib import Path


SUBJECT_PROMPTS = {
    "product": [
        "pet clothes displayed on a mannequin",
        "dog clothes on a display stand without a dog",
    ],
    "model": [
        "a dog wearing pet clothes",
        "a pet model dog wearing clothes",
    ],
}

VIEW_PROMPTS = {
    "product": {
        "front": [
            "front view of pet clothes on a mannequin, chest side visible, no leash ring visible",
            "front view of a dog vest on a mannequin",
        ],
        "side": [
            "side view of pet clothes on a mannequin",
            "profile view of pet clothes on a mannequin",
        ],
        "back": [
            "back view of pet clothes on a mannequin, back side visible, leash ring visible",
            "rear view of pet clothes on a mannequin",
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
            report[str(image)] = {
                "subject": subject,
                "view": view,
                "score": round(view_scores[view], 4),
                "subject_score": round(subject_scores[subject], 4),
                "subject_scores": {key: round(value, 4) for key, value in subject_scores.items()},
                "view_scores": {key: round(value, 4) for key, value in view_scores.items()},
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
                    "Missing optional dependency 'transformers'. Install project dependencies to enable visual view classification."
                ) from exc
            self._pipeline = pipeline(
                task="zero-shot-image-classification",
                model="openai/clip-vit-base-patch32",
            )
        return self._pipeline
