from __future__ import annotations

from collections.abc import Awaitable, Callable
from time import perf_counter
from typing import Any, TypeVar
from uuid import uuid4

from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from src.graph_assessment_service import __version__
from src.graph_assessment_service.application import (
    AssessmentInputError,
    AssessmentProvider,
    CapabilityNotImplementedError,
)
from src.graph_assessment_service.engine_provider import EngineAssessmentProvider
from src.graph_assessment_service.schemas import (
    CatalogueFeedbackRequest,
    EditDistanceRequest,
    EditDistanceResult,
    FeedbackResult,
    HealthStatus,
    InvalidParam,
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
    ProblemDetails,
    RequestMeta,
    ResponseEnvelope,
)
from src.knowledge.wordnet import DATA_DIR


class AssessmentAPI(FastAPI):
    def openapi(self) -> dict[str, Any]:
        if self.openapi_schema is not None:
            return self.openapi_schema
        schema = super().openapi()
        for path in schema["paths"].values():
            for operation in path.values():
                if not isinstance(operation, dict):
                    continue
                responses = operation.get("responses", {})
                if responses.pop("422", None) is not None:
                    responses["400"] = {
                        "description": "The request does not satisfy the public API contract.",
                        "content": {
                            "application/problem+json": {"schema": {"$ref": "#/components/schemas/ProblemDetails"}}
                        },
                    }
                if "501" in responses:
                    content = responses["501"]["content"]
                    content["application/problem+json"] = content.pop("application/json")
        return schema


app = AssessmentAPI(
    title="Graph Assessment Service",
    description="Assessment and feedback orchestration for ER diagrams.",
    version=__version__,
)

provider: AssessmentProvider = EngineAssessmentProvider()


@app.exception_handler(RequestValidationError)
async def request_validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    request_id = getattr(request.state, "request_id", None)
    invalid_params = [
        InvalidParam(
            name=".".join(str(part) for part in error["loc"] if part != "body"),
            reason=error["msg"],
        )
        for error in exc.errors()
    ]
    problem = ProblemDetails(
        type="https://api.aladin.local/problems/request-validation",
        title="Request validation failed",
        status=status.HTTP_400_BAD_REQUEST,
        detail="The request does not satisfy the public API contract.",
        instance=request.url.path,
        code="REQUEST_VALIDATION_FAILED",
        request_id=request_id,
        invalid_params=invalid_params,
    )
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        media_type="application/problem+json",
        content=problem.model_dump(by_alias=True, exclude_none=True),
    )


@app.exception_handler(CapabilityNotImplementedError)
async def capability_not_implemented(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, CapabilityNotImplementedError)
    request_id = getattr(request.state, "request_id", None)
    problem = ProblemDetails(
        type="https://api.aladin.local/problems/capability-not-implemented",
        title="Capability not implemented",
        status=status.HTTP_501_NOT_IMPLEMENTED,
        detail=str(exc),
        instance=request.url.path,
        code="CAPABILITY_NOT_IMPLEMENTED",
        request_id=request_id,
    )
    return JSONResponse(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        media_type="application/problem+json",
        content=problem.model_dump(by_alias=True, exclude_none=True),
    )


@app.middleware("http")
async def request_context(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    request.state.request_id = request.headers.get("X-Request-ID", str(uuid4()))
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


@app.get("/health", response_model=HealthStatus, tags=["Health"])
@app.get("/health/live", response_model=HealthStatus, tags=["Health"])
def liveness() -> HealthStatus:
    return HealthStatus(status="ok", version=__version__)


@app.get(
    "/health/ready",
    response_model=HealthStatus,
    responses={503: {"model": HealthStatus, "description": "A required assessment provider is unavailable."}},
    tags=["Health"],
)
def readiness() -> Response:
    ready = (DATA_DIR / "wn.db").is_file()
    result = HealthStatus(
        status="ready" if ready else "not-ready",
        version=__version__,
        providers={"assessment": ready},
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=result.model_dump(by_alias=True),
    )


ResultT = TypeVar("ResultT")


def execute(request: Request, operation: Callable[[], ResultT]) -> ResponseEnvelope[ResultT]:
    started = perf_counter()
    try:
        result = operation()
    except AssessmentInputError as exc:
        raise RequestValidationError([{"loc": ("body", exc.field), "msg": str(exc)}]) from exc
    duration_ms = int((perf_counter() - started) * 1000)
    return ResponseEnvelope(
        data=result,
        meta=RequestMeta(
            request_id=request.state.request_id,
            duration_ms=duration_ms,
        ),
    )


NOT_IMPLEMENTED_RESPONSE: dict[int | str, dict[str, Any]] = {
    501: {
        "model": ProblemDetails,
        "description": "The requested capability is unavailable.",
    }
}


@app.post(
    "/v1/isomorphism/check",
    response_model=ResponseEnvelope[IsomorphismResult],
    tags=["Assessment"],
)
def check_isomorphism(body: IsomorphismRequest, request: Request) -> ResponseEnvelope[IsomorphismResult]:
    return execute(request, lambda: provider.check_isomorphism(body))


@app.post(
    "/v1/edit-distance",
    response_model=ResponseEnvelope[EditDistanceResult],
    responses=NOT_IMPLEMENTED_RESPONSE,
    tags=["Assessment"],
)
def calculate_edit_distance(body: EditDistanceRequest, request: Request) -> ResponseEnvelope[EditDistanceResult]:
    return execute(request, lambda: provider.calculate_edit_distance(body))


@app.post(
    "/v1/mappings",
    response_model=ResponseEnvelope[Mapping],
    tags=["Assessment"],
)
def create_mapping(body: MappingRequest, request: Request) -> ResponseEnvelope[Mapping]:
    return execute(request, lambda: provider.create_mapping(body))


@app.post(
    "/v1/feedback/catalogue",
    response_model=ResponseEnvelope[FeedbackResult],
    tags=["Feedback"],
)
def generate_catalogue_feedback(body: CatalogueFeedbackRequest, request: Request) -> ResponseEnvelope[FeedbackResult]:
    return execute(request, lambda: provider.generate_catalogue_feedback(body))


@app.post(
    "/v1/feedback/llm",
    response_model=ResponseEnvelope[FeedbackResult],
    responses=NOT_IMPLEMENTED_RESPONSE,
    tags=["Feedback"],
)
def generate_llm_feedback(body: LlmFeedbackRequest, request: Request) -> ResponseEnvelope[FeedbackResult]:
    return execute(request, lambda: provider.generate_llm_feedback(body))


@app.post(
    "/v1/labels/normalize",
    response_model=ResponseEnvelope[LabelNormalizationResult],
    responses=NOT_IMPLEMENTED_RESPONSE,
    tags=["Labels"],
)
def normalize_labels(body: LabelNormalizationRequest, request: Request) -> ResponseEnvelope[LabelNormalizationResult]:
    return execute(request, lambda: provider.normalize_labels(body))


@app.post(
    "/v1/notations/validate",
    response_model=ResponseEnvelope[NotationValidationResult],
    tags=["Notations"],
)
def validate_notation(body: NotationValidationRequest, request: Request) -> ResponseEnvelope[NotationValidationResult]:
    return execute(request, lambda: provider.validate_notation(body))


@app.post(
    "/v1/notations/transform",
    response_model=ResponseEnvelope[NotationTransformationResult],
    responses=NOT_IMPLEMENTED_RESPONSE,
    tags=["Notations"],
)
def transform_notation(
    body: NotationTransformationRequest,
    request: Request,
) -> ResponseEnvelope[NotationTransformationResult]:
    return execute(request, lambda: provider.transform_notation(body))
