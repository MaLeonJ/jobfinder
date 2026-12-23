"""Soporte opcional de clasificación local ligera (solo corre si están instaladas las librerías extra)."""

from __future__ import annotations

import os
from typing import Any, Optional

ML_ENABLED_ENV = os.environ.get("JOBFINDER_ENABLE_ML", "1").strip().lower() not in ("0", "false", "no")


def ml_capabilities() -> dict[str, bool]:
    """Revisa qué librerías opcionales de clasificación están disponibles en este Python."""
    if not ML_ENABLED_ENV:
        return {"enabled": False, "model2vec": False, "sqlite_vec": False, "sklearn": False}

    def _has(mod: str) -> bool:
        try:
            __import__(mod)
            return True
        except ImportError:
            return False

    return {
        "enabled": True,
        "model2vec": _has("model2vec"),
        "sqlite_vec": _has("sqlite_vec"),
        "sklearn": _has("sklearn"),
    }


def refine_ambiguous_with_ml(
    text: str,
    feedback_samples: Optional[list[dict[str, Any]]] = None,
) -> Optional[dict[str, Any]]:
    """Usa tus correcciones previas si ya hay suficientes ejemplos equilibrados y están instaladas las librerías."""
    caps = ml_capabilities()
    if not (caps["enabled"] and caps["model2vec"] and caps["sklearn"]):
        return None
    if not feedback_samples or len(feedback_samples) < 15:
        return None

    # Exijo al menos 2 categorías con 5 ejemplos cada una para no sesgar los resultados
    counts: dict[str, int] = {}
    for s in feedback_samples:
        lbl = str(s.get("correct_value") or "").strip()
        if lbl:
            counts[lbl] = counts.get(lbl, 0) + 1
    valid_classes = [k for k, v in counts.items() if v >= 5]
    if len(valid_classes) < 2:
        return None

    try:
        from model2vec import StaticModel
        from sklearn.linear_model import LogisticRegression

        model = StaticModel.from_pretrained("minishlab/potion-base-8M")
        texts = [str(s.get("text") or "") for s in feedback_samples if s.get("correct_value") in valid_classes]
        labels = [str(s["correct_value"]) for s in feedback_samples if s.get("correct_value") in valid_classes]
        X = model.encode(texts)
        clf = LogisticRegression(max_iter=200)
        clf.fit(X, labels)
        probs = clf.predict_proba(model.encode([text]))[0]
        best_idx = int(probs.argmax())
        return {
            "label": str(clf.classes_[best_idx]),
            "confidence": round(float(probs[best_idx]), 2),
        }
    except Exception:
        return None
