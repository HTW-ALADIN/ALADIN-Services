from __future__ import annotations

from typing import Annotated, Generic, Literal, Self, TypeVar

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    NonNegativeInt,
    PositiveInt,
    StringConstraints,
    model_validator,
)


def to_camel(value: str) -> str:
    first, *rest = value.split("_")
    return first + "".join(part.capitalize() for part in rest)


class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        extra="forbid",
        populate_by_name=True,
        serialize_by_alias=True,
    )


Identifier = Annotated[str, StringConstraints(min_length=1, max_length=200)]
ErdNotationId = Annotated[str, StringConstraints(pattern=r"^erd(?:[_-].+)?$")]
Locale = Annotated[str, StringConstraints(pattern=r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")]
GraphType = Literal["directed", "undirected"]
ElementKind = Literal["node", "edge"]
LabelVerdict = Literal["missing", "identical", "spelling", "synonym", "compound", "different"]
LabelStrategy = Literal["exact", "spelling", "synonym", "compound"]
MappingStep = Literal["isomorphism", "structure", "labels", "attributes"]


def default_label_strategies() -> list[LabelStrategy]:
    return ["exact", "spelling", "synonym", "compound"]


def default_mapping_steps() -> list[MappingStep]:
    return ["isomorphism", "structure", "labels", "attributes"]


class GraphOptions(ApiModel):
    type: GraphType = "directed"


class GraphNode(ApiModel):
    key: Identifier
    attributes: dict[str, JsonValue] = Field(default_factory=dict)


class GraphEdge(ApiModel):
    key: Identifier
    source: Identifier
    target: Identifier
    attributes: dict[str, JsonValue] = Field(default_factory=dict)


class Graph(ApiModel):
    options: GraphOptions = Field(default_factory=GraphOptions)
    nodes: list[GraphNode] = Field(default_factory=list, max_length=10_000)
    edges: list[GraphEdge] = Field(default_factory=list, max_length=20_000)

    @model_validator(mode="after")
    def validate_graph_invariants(self) -> Self:
        node_ids = [node.key for node in self.nodes]
        edge_ids = [edge.key for edge in self.edges]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("node keys must be unique")
        if len(edge_ids) != len(set(edge_ids)):
            raise ValueError("edge keys must be unique")
        known_nodes = set(node_ids)
        missing_endpoints = sorted(
            {endpoint for edge in self.edges for endpoint in (edge.source, edge.target) if endpoint not in known_nodes}
        )
        if missing_endpoints:
            raise ValueError(f"edge endpoints must reference existing nodes: {missing_endpoints}")
        return self


class PartialGraph(ApiModel):
    node_ids: list[Identifier] = Field(default_factory=list)
    edge_ids: list[Identifier] = Field(default_factory=list)


class ReferenceSolution(ApiModel):
    reference_id: Identifier
    graph: Graph


class Notation(ApiModel):
    id: ErdNotationId = "erd_schlageter"
    version: Identifier = "1.0"
    definition: dict[str, object] | None = None


class Grammar(ApiModel):
    id: Identifier
    version: Identifier
    rules: list[dict[str, object]] = Field(default_factory=list)


class ElementRef(ApiModel):
    kind: ElementKind
    id: Identifier


class Correspondence(ApiModel):
    node_pairs: list[tuple[Identifier, Identifier]] = Field(default_factory=list)
    edge_pairs: list[tuple[Identifier, Identifier]] = Field(default_factory=list)


class MappingOptions(ApiModel):
    label_strategies: list[LabelStrategy] = Field(default_factory=default_label_strategies)
    steps: list[MappingStep] = Field(default_factory=default_mapping_steps)
    minimum_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    compare_labels: bool = True
    compare_attributes: list[str] = Field(default_factory=list)


class SynonymDictionary(ApiModel):
    locale: Locale
    entries: dict[str, list[str]]


class MappingEntry(ApiModel):
    student_element: ElementRef
    reference_element: ElementRef
    label_verdict: LabelVerdict | None = None
    evidence: list[dict[str, JsonValue]] = Field(default_factory=list)


class Mapping(ApiModel):
    reference_id: Identifier
    entries: list[MappingEntry] = Field(default_factory=list)
    unmapped_student_elements: list[ElementRef] = Field(default_factory=list)
    unmapped_reference_elements: list[ElementRef] = Field(default_factory=list)
    unresolved_candidates: list[dict[str, object]] = Field(default_factory=list)
    score: float = Field(default=0.0, ge=0.0, le=1.0)


class EditOperation(ApiModel):
    id: Identifier
    sequence: NonNegativeInt
    type: Literal[
        "nodeInsert",
        "nodeDelete",
        "nodeAttributeUpdate",
        "edgeInsert",
        "edgeDelete",
        "edgeAttributeUpdate",
    ]
    cost: NonNegativeInt = 1
    student_element: ElementRef | None = None
    reference_element: ElementRef | None = None
    after: JsonValue = None
    assumptions: list[str] = Field(default_factory=list)


class Feedback(ApiModel):
    feedback_text: str
    error_class_id: Identifier
    error_location: PartialGraph
    operation_ids: list[Identifier] = Field(default_factory=list)
    distance: NonNegativeInt | None = None
    audience: Literal["student", "assessor", "system"] = "student"
    disclosure_level: Literal["hint", "explanation", "solution", "internalEvidence"] = "explanation"


class ErrorCatalogueEntry(ApiModel):
    error_class_id: Identifier
    title: str
    detection: Literal["ingest", "validation", "signature", "pattern", "glossary"]
    feedback_templates: dict[Locale, str]
    point_deduction: NonNegativeInt | None = None
    severity: Literal["info", "warning", "error"] = "error"


class ErrorCatalogue(ApiModel):
    id: Identifier
    version: Identifier
    notation_id: ErdNotationId = "erd_schlageter"
    entries: list[ErrorCatalogueEntry] = Field(default_factory=list)
    maximum_points: NonNegativeInt | None = None


class NotationError(ApiModel):
    code: Identifier
    message: str
    severity: Literal["info", "warning", "error"] = "error"
    location: PartialGraph
    details: dict[str, JsonValue] = Field(default_factory=dict)


class RequestMeta(ApiModel):
    request_id: Identifier
    duration_ms: NonNegativeInt


T = TypeVar("T")


class ResponseEnvelope(ApiModel, Generic[T]):
    data: T
    meta: RequestMeta


class IsomorphismRequest(ApiModel):
    notation: Notation = Field(default_factory=Notation)
    student_solution: Graph
    reference_solutions: Annotated[list[ReferenceSolution], Field(min_length=1, max_length=20)]
    mapping_options: MappingOptions = Field(default_factory=lambda: MappingOptions(compare_labels=False))


class IsomorphismResult(ApiModel):
    isomorphic: bool
    matched_reference_id: Identifier | None = None
    correspondence: Correspondence | None = None


class EditDistanceRequest(ApiModel):
    notation: Notation = Field(default_factory=Notation)
    student_solution: Graph
    reference_solutions: Annotated[list[ReferenceSolution], Field(min_length=1, max_length=20)]
    distance_option: Literal["distance", "operation", "operations"] = "operation"
    mapping_options: MappingOptions | None = None
    locale: Locale = Field(default="de", validation_alias=AliasChoices("locale", "countryCode"))


class EditDistanceResult(ApiModel):
    reference_id: Identifier
    distance: NonNegativeInt
    exact: bool
    operations: list[EditOperation] = Field(default_factory=list)


class MappingRequest(ApiModel):
    notation: Notation = Field(default_factory=Notation)
    student_solution: Graph
    reference_solutions: Annotated[list[ReferenceSolution], Field(min_length=1, max_length=20)]
    mapping_options: MappingOptions = Field(default_factory=MappingOptions)
    synonym_dictionary: SynonymDictionary | None = None
    locale: Locale = Field(default="de", validation_alias=AliasChoices("locale", "countryCode"))


class CatalogueFeedbackRequest(MappingRequest):
    catalogue: ErrorCatalogue
    proximity_strategy: Literal["minimalErrorCount", "editDistance", "minimalPointDeduction"]
    include_label_questions: bool = True


class LlmFeedbackRequest(MappingRequest):
    prompt: Annotated[str, StringConstraints(min_length=1, max_length=20_000)]


class FeedbackResult(ApiModel):
    reference_id: Identifier
    feedback: list[Feedback] = Field(default_factory=list)
    suggested_points: NonNegativeInt | None = None


class LabelNormalizationRequest(ApiModel):
    student_solution: Graph
    normalization_strategy: Literal["none", "lowercase", "lemma", "stemming", "caseFoldAndLemma"]
    notation: Notation = Field(default_factory=Notation)
    locale: Locale = Field(default="de", validation_alias=AliasChoices("locale", "countryCode"))


class LabelChange(ApiModel):
    element: ElementRef
    original: str
    normalized: str


class LabelNormalizationResult(ApiModel):
    graph: Graph
    changes: list[LabelChange] = Field(default_factory=list)


class NotationValidationRequest(ApiModel):
    diagram: Graph
    notation: Notation = Field(default_factory=Notation)
    diagram_role: Literal["student", "reference"] = "student"


class NotationValidationResult(ApiModel):
    valid: bool
    errors: list[NotationError] = Field(default_factory=list)


class NotationTransformationRequest(ApiModel):
    diagram: Graph
    transformation_grammar: Grammar
    source_notation: Notation
    target_notation: Notation
    maximum_steps: PositiveInt = 100


class NotationTransformationResult(ApiModel):
    transformed: Graph
    applied_rule_ids: list[Identifier] = Field(default_factory=list)
    target_validation: NotationValidationResult


class HealthStatus(ApiModel):
    status: Literal["ok", "ready", "not-ready"]
    version: str
    providers: dict[str, bool] = Field(default_factory=dict)


class InvalidParam(ApiModel):
    name: str
    reason: str


class ProblemDetails(ApiModel):
    type: str
    title: str
    status: int
    detail: str
    instance: str
    code: Identifier
    request_id: Identifier | None = None
    invalid_params: list[InvalidParam] = Field(default_factory=list)
