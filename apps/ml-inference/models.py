"""Pinned local ML model registry stubs for rag-ml-inference (ADR-0005, ADR-0013)."""

from __future__ import annotations

from dataclasses import dataclass

from core.config import MlInferenceSettings


@dataclass(frozen=True, slots=True)
class PinnedModelSpec:
    """Immutable descriptor for one local ML inference model."""

    role: str
    model_id: str
    loaded: bool = False


@dataclass(frozen=True, slots=True)
class ModelRegistry:
    """Holds the three pinned model specs owned exclusively by rag-ml-inference."""

    presidio_ner: PinnedModelSpec
    reranker: PinnedModelSpec
    nli: PinnedModelSpec

    @classmethod
    def from_settings(cls, settings: MlInferenceSettings) -> ModelRegistry:
        """Build a Sprint 0 stub registry from validated MlInferenceSettings."""
        return cls(
            presidio_ner=PinnedModelSpec(
                role="presidio_ner",
                model_id=settings.presidio_spacy_model,
                loaded=False,
            ),
            reranker=PinnedModelSpec(
                role="reranker",
                model_id=settings.reranker_model,
                loaded=False,
            ),
            nli=PinnedModelSpec(
                role="nli",
                model_id=settings.nli_model,
                loaded=False,
            ),
        )

    def health_summary(self) -> dict[str, dict[str, object]]:
        """Serialize model pin metadata for /internal/v1/health."""
        return {
            "ner": {
                "model_id": self.presidio_ner.model_id,
                "loaded": self.presidio_ner.loaded,
            },
            "reranker": {
                "model_id": self.reranker.model_id,
                "loaded": self.reranker.loaded,
            },
            "nli": {
                "model_id": self.nli.model_id,
                "loaded": self.nli.loaded,
            },
        }
