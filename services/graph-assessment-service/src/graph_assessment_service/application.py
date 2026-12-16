from __future__ import annotations

from typing import Protocol

from src.graph_assessment_service.schemas import (
    CatalogueFeedbackRequest,
    EditDistanceRequest,
    EditDistanceResult,
    FeedbackResult,
    IsomorphismRequest,
    IsomorphismResult,
    LabelNormalizationRequest,
    LabelNormalizationResult,
    LlmFeedbackRequest,
    Mapping,
    MappingRequest,
    NotationTransformationRequest,
    NotationTransformationResult,
    NotationValidationRequest,
    NotationValidationResult,
)


class AssessmentProvider(Protocol):
    """Port implemented by local thesis code or downstream ALADIN adapters."""

    def check_isomorphism(self, request: IsomorphismRequest) -> IsomorphismResult: ...

    def calculate_edit_distance(self, request: EditDistanceRequest) -> EditDistanceResult: ...

    def create_mapping(self, request: MappingRequest) -> Mapping: ...

    def generate_catalogue_feedback(self, request: CatalogueFeedbackRequest) -> FeedbackResult: ...

    def generate_llm_feedback(self, request: LlmFeedbackRequest) -> FeedbackResult: ...

    def normalize_labels(self, request: LabelNormalizationRequest) -> LabelNormalizationResult: ...

    def validate_notation(self, request: NotationValidationRequest) -> NotationValidationResult: ...

    def transform_notation(self, request: NotationTransformationRequest) -> NotationTransformationResult: ...


class CapabilityNotImplementedError(NotImplementedError):
    def __init__(self, capability: str) -> None:
        super().__init__(f"Capability '{capability}' has not been connected to an assessment provider")


class AssessmentInputError(ValueError):
    def __init__(self, field: str, detail: str) -> None:
        self.field = field
        super().__init__(detail)
