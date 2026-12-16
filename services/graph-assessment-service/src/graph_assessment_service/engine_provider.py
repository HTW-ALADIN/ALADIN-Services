from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, cast

from src.graph_assessment_service.application import AssessmentInputError, CapabilityNotImplementedError
from src.graph_assessment_service.schemas import (
    CatalogueFeedbackRequest,
    EditDistanceRequest,
    EditDistanceResult,
    EditOperation,
    ElementKind,
    ElementRef,
    ErrorCatalogue,
    Feedback,
    FeedbackResult,
    Graph,
    IsomorphismRequest,
    IsomorphismResult,
    LabelChange,
    LabelNormalizationRequest,
    LabelNormalizationResult,
    LlmFeedbackRequest,
    Mapping,
    MappingEntry,
    MappingOptions,
    MappingRequest,
    Notation,
    NotationError,
    NotationTransformationRequest,
    NotationTransformationResult,
    NotationValidationRequest,
    NotationValidationResult,
    PartialGraph,
    ReferenceSolution,
)
from src.loading.convert import make_graph
from src.loading.validate import validate
from src.mapping import build_mapping
from src.mapping.isomorphism import is_isomorphic
from src.mapping.labels import label_kind
from src.mapping.labels.normalization import normalize
from src.notation import load_catalog, load_notation, load_transforms
from src.notation.catalog import Catalog as EngineCatalog
from src.report import apply_ops, deductions, describe, deviations, observe, open_questions
from src.report.catalog import classify
from src.transform import find_transforms


@dataclass(frozen=True)
class Assessment:
    reference_id: str
    reference: Any
    student: Any
    mapping: Any
    operations: list[dict[str, Any]]
    classes: list[dict[str, Any]]
    points: dict[str, Any] | None
    catalog: Any


class EngineAssessmentProvider:
    """Adapter from the public API models to the existing ER assessment engine."""

    def check_isomorphism(self, request: IsomorphismRequest) -> IsomorphismResult:
        _check_mapping_options(request.mapping_options, compare_labels=False)
        notation = _registered_notation(request.notation)
        student = _engine_graph(request.student_solution, request.notation.id, notation)

        for reference in request.reference_solutions:
            reference_graph = _engine_graph(reference.graph, request.notation.id, notation)
            if is_isomorphic(reference_graph, student, notation):
                return IsomorphismResult(isomorphic=True, matched_reference_id=reference.reference_id)

        return IsomorphismResult(isomorphic=False)

    def calculate_edit_distance(self, request: EditDistanceRequest) -> EditDistanceResult:
        _check_mapping_options(request.mapping_options)
        notation = _registered_notation(request.notation)
        student = _engine_graph(request.student_solution, request.notation.id, notation)
        candidates = []
        for reference in request.reference_solutions:
            ref = _engine_graph(reference.graph, request.notation.id, notation)
            if is_isomorphic(ref, student, notation):
                return EditDistanceResult(reference_id=reference.reference_id, distance=0, exact=True)
            mapping = build_mapping(ref, student, notation)
            operations = deviations(ref, student, mapping, notation)
            if any(
                op["op"] != "add" and "endpoints" in op and student.number_of_edges(*op["endpoints"]) != 1
                for op in operations
            ):
                continue
            repaired, ineffective = apply_ops(student, operations)
            if not ineffective and is_isomorphic(ref, repaired, notation):
                candidates.append((reference.reference_id, operations))

        if not candidates:
            raise CapabilityNotImplementedError("edit-distance for these diagrams")
        reference_id, operations = min(candidates, key=lambda item: len(item[1]))
        return EditDistanceResult(
            reference_id=reference_id,
            distance=len(operations),
            exact=not operations,
            operations=_edit_operations(operations, student) if request.distance_option != "distance" else [],
        )

    def create_mapping(self, request: MappingRequest) -> Mapping:
        _check_mapping_options(request.mapping_options)
        _check_synonym_dictionary(request)
        notation = _registered_notation(request.notation)
        student = _engine_graph(request.student_solution, request.notation.id, notation)
        candidates = []

        for reference in request.reference_solutions:
            reference_graph = _engine_graph(reference.graph, request.notation.id, notation)
            engine_mapping = build_mapping(reference_graph, student, notation)
            candidates.append(_public_mapping(reference, reference_graph, student, engine_mapping))

        return max(candidates, key=lambda item: item.score)

    def generate_catalogue_feedback(self, request: CatalogueFeedbackRequest) -> FeedbackResult:
        _check_mapping_options(request.mapping_options)
        _check_synonym_dictionary(request)
        notation = _registered_notation(request.notation)
        notation_id = request.notation.id
        student = _engine_graph(request.student_solution, notation_id, notation)
        catalog = _engine_catalog(request.catalogue, notation_id, request.locale)
        transforms = load_transforms(notation_id)
        violations = validate(student, notation, notation.rules["connected"])
        assessments = [
            _assess_reference(
                reference.reference_id,
                _engine_graph(reference.graph, notation_id, notation),
                student,
                notation,
                catalog,
                transforms,
                violations,
                request.catalogue.maximum_points,
            )
            for reference in request.reference_solutions
        ]
        selected = min(assessments, key=lambda item: _proximity(item, request.proximity_strategy))
        operation_ids = {id(source): f"op-{sequence + 1}" for sequence, source in enumerate(selected.operations)}
        feedback = [
            _feedback_item(instance, selected, operation_ids)
            for instance in selected.classes
            if instance.get("verdict") != "accepted"
        ]

        if request.include_label_questions:
            pairs, unresolved = observe(selected.reference, selected.student, selected.mapping)
            feedback.extend(
                Feedback(
                    feedback_text=question,
                    error_class_id="erd:mapping-question",
                    error_location=PartialGraph(),
                    distance=len(selected.operations),
                    disclosure_level="hint",
                )
                for question in open_questions(pairs, unresolved)
            )

        remaining = selected.points.get("remaining") if selected.points else None
        return FeedbackResult(
            reference_id=selected.reference_id,
            feedback=feedback,
            suggested_points=remaining,
        )

    def generate_llm_feedback(self, request: LlmFeedbackRequest) -> FeedbackResult:
        raise CapabilityNotImplementedError("llm-feedback")

    def normalize_labels(self, request: LabelNormalizationRequest) -> LabelNormalizationResult:
        _registered_notation(request.notation)
        if request.locale.split("-", 1)[0].lower() != "de" and request.normalization_strategy in {
            "lemma",
            "stemming",
            "caseFoldAndLemma",
        }:
            raise CapabilityNotImplementedError(f"label-normalization:{request.locale}")

        graph = request.student_solution.model_copy(deep=True)
        changes: list[LabelChange] = []

        for node in graph.nodes:
            _normalize_element(node.attributes, ElementRef(kind="node", id=node.key), request, changes)

        for edge in graph.edges:
            _normalize_element(edge.attributes, ElementRef(kind="edge", id=edge.key), request, changes)

        return LabelNormalizationResult(graph=graph, changes=changes)

    def validate_notation(self, request: NotationValidationRequest) -> NotationValidationResult:
        notation = _registered_notation(request.notation)
        graph = _engine_graph(request.diagram, request.notation.id, notation)
        violations = validate(graph, notation, notation.rules["connected"])
        errors = [
            NotationError(
                code=violation["rule"],
                message=violation["text"],
                location=PartialGraph(node_ids=violation.get("affected", [])),
                details={"diagramRole": request.diagram_role},
            )
            for violation in violations
        ]
        return NotationValidationResult(valid=not errors, errors=errors)

    def transform_notation(self, request: NotationTransformationRequest) -> NotationTransformationResult:
        raise CapabilityNotImplementedError("notation-transformation")


def _assess_reference(
    reference_id: str,
    reference: Any,
    student: Any,
    notation: Any,
    catalog: Any,
    declarations: Any,
    violations: list[dict[str, Any]],
    maximum_points: int | None,
) -> Assessment:
    mapping = build_mapping(reference, student, notation)
    transforms = find_transforms(reference, student, mapping, declarations, notation=notation)
    operations = deviations(reference, student, mapping, notation)
    classes = classify(operations, reference, student, mapping, violations, notation, catalog, transforms)
    return Assessment(
        reference_id=reference_id,
        reference=reference,
        student=student,
        mapping=mapping,
        operations=operations,
        classes=classes,
        points=deductions(classes, catalog.scoring, maximum=maximum_points),
        catalog=catalog,
    )


def _check_mapping_options(options: MappingOptions | None, *, compare_labels: bool = True) -> None:
    if options is not None and options != MappingOptions(compare_labels=compare_labels):
        raise AssessmentInputError("mappingOptions", "Use the default mapping settings for this engine.")


def _check_synonym_dictionary(request: MappingRequest) -> None:
    if request.synonym_dictionary is not None:
        raise AssessmentInputError("synonymDictionary", "Use the bundled OdeNet dictionary.")


def _registered_notation(requested: Notation) -> Any:
    if requested.id != "erd_schlageter":
        raise AssessmentInputError("notation.id", "Unknown ER notation. Use erd_schlageter.")
    if requested.version != "1.0":
        raise AssessmentInputError("notation.version", "Use the registered ER notation version 1.0.")
    if requested.definition is not None:
        raise AssessmentInputError("notation.definition", "Inline notation definitions are unsupported.")
    return load_notation(requested.id)


def _engine_graph(graph: Graph, notation_id: str, notation: Any) -> Any:
    converted = make_graph(notation)
    converted.graph["schema"] = f"{notation_id}.v1"
    for node in graph.nodes:
        converted.add_node(node.key)
        converted.nodes[node.key].update(node.attributes)
    for edge in graph.edges:
        converted.add_edge(edge.source, edge.target, key=edge.key)
        converted[edge.source][edge.target][edge.key].update(edge.attributes)
    return converted


def _public_mapping(reference: ReferenceSolution, ref: Any, sub: Any, engine_mapping: Any) -> Mapping:
    entries = []
    for ref_id, sub_id in engine_mapping.pairs.items():
        source = engine_mapping.source.get(ref_id, "region")
        verdict = label_kind(ref.nodes[ref_id].get("label"), sub.nodes[sub_id].get("label"))
        entries.append(
            MappingEntry(
                student_element=ElementRef(kind="node", id=str(sub_id)),
                reference_element=ElementRef(kind="node", id=str(ref_id)),
                label_verdict=cast(Any, verdict),
                evidence=[{"source": source}],
            )
        )

    total = max(ref.number_of_nodes(), sub.number_of_nodes(), 1)
    return Mapping(
        reference_id=reference.reference_id,
        entries=entries,
        unmapped_student_elements=[ElementRef(kind="node", id=str(node)) for node in engine_mapping.unmatched_sub],
        unmapped_reference_elements=[ElementRef(kind="node", id=str(node)) for node in engine_mapping.unmatched_ref],
        unresolved_candidates=list(engine_mapping.ambiguous),
        score=len(entries) / total,
    )


EDIT_OPERATION_TYPES = {
    ("node", "add"): "nodeInsert",
    ("node", "remove"): "nodeDelete",
    ("node", "modify"): "nodeAttributeUpdate",
    ("edge", "add"): "edgeInsert",
    ("edge", "remove"): "edgeDelete",
    ("edge", "modify"): "edgeAttributeUpdate",
}


def _edit_operations(operations: list[dict[str, Any]], student_graph: Any) -> list[EditOperation]:
    converted = []
    reserved_edge_keys = {key for _, _, key in student_graph.edges(keys=True)}
    for sequence, operation in enumerate(operations):
        operation_id = f"op-{sequence + 1}"
        target: ElementKind = "edge" if "endpoints" in operation else "node"
        action = operation["op"]
        operation_type = EDIT_OPERATION_TYPES[target, action]
        student_element = None
        reference_element = None
        reference_key = operation.get("ref_id")
        if action != "add":
            if target == "edge":
                u, v = operation["endpoints"]
                (student_key,) = student_graph[u][v]
            else:
                student_key = operation["id"]
            student_element = ElementRef(kind=target, id=student_key)
        if reference_key is not None:
            reference_element = ElementRef(kind=target, id=reference_key)
        assumptions = [json.dumps(operation["assumed"], ensure_ascii=False)] if "assumed" in operation else []
        after = {key: value for key, value in operation.items() if key in {"type", "label", "properties", "endpoints"}}
        if action == "add":
            if target == "edge":
                student_key = operation_id
                suffix = 0
                while student_key is None or student_key in reserved_edge_keys:
                    suffix += 1
                    student_key = f"{operation_id}-edge-{suffix}"
                reserved_edge_keys.add(student_key)
            else:
                student_key = operation["id"]
            after["key"] = student_key
        converted.append(
            EditOperation(
                id=operation_id,
                sequence=sequence,
                type=cast(Any, operation_type),
                student_element=student_element,
                reference_element=reference_element,
                after=cast(Any, after or None),
                assumptions=assumptions,
            )
        )
    return converted


def _feedback_item(
    instance: dict[str, Any],
    assessment: Assessment,
    operation_ids: dict[int, str],
) -> Feedback:
    claims = instance.get("claims", [])
    rendered = describe(
        claims,
        assessment.reference,
        assessment.student,
        instances=[instance],
        catalog=assessment.catalog,
    )
    text = " ".join(rendered) or instance.get("reason") or instance.get("name") or "Unclassified discrepancy"
    related = [operation_ids[id(claim)] for claim in claims if id(claim) in operation_ids]
    sub_element = instance.get("sub_element")
    node_ids = []
    if isinstance(sub_element, str) and sub_element in assessment.student:
        node_ids = [sub_element]
    elif isinstance(sub_element, list):
        node_ids = [str(node) for node in sub_element if node in assessment.student]

    class_id = str(instance.get("class") or "unclassified")
    return Feedback(
        feedback_text=str(text),
        error_class_id=f"erd:{class_id}",
        error_location=PartialGraph(node_ids=node_ids),
        operation_ids=related,
        distance=len(related) or None,
    )


def _proximity(assessment: Assessment, strategy: str) -> int:
    if strategy == "minimalErrorCount":
        return sum(1 for instance in assessment.classes if instance.get("verdict") != "accepted")
    if strategy == "minimalPointDeduction":
        return int(assessment.points.get("total", 0)) if assessment.points else 0
    return len(assessment.operations)


def _engine_catalog(catalogue: ErrorCatalogue, notation_id: str, locale: str) -> Any:
    if catalogue.notation_id != notation_id:
        raise AssessmentInputError("catalogue.notationId", "Select a catalogue for the requested notation.")
    if not catalogue.entries:
        if (catalogue.id, catalogue.version) != (notation_id, "1.0"):
            raise AssessmentInputError("catalogue", "Use the registered catalogue ID and version or supply entries.")
        return load_catalog(notation_id)

    classes = []
    scoring_rules = {}
    for entry in catalogue.entries:
        templates = {language.lower(): template for language, template in entry.feedback_templates.items()}
        language = locale.lower()
        template = templates.get(language) or templates.get(language.split("-", 1)[0]) or templates.get("de")
        converted: dict[str, Any] = {
            "id": entry.error_class_id,
            "kennung": entry.error_class_id,
            "name": entry.title,
            "feedback": template or entry.title,
        }
        if entry.point_deduction is not None:
            points = {"abzug": entry.point_deduction, "modus": "je_instanz"}
            converted["punkte"] = points
            scoring_rules[entry.error_class_id] = points
        classes.append(converted)

    scoring = None
    if scoring_rules or catalogue.maximum_points is not None:
        scoring = {"vorbehalt": "voll", "max": {}, "klassen": scoring_rules}
    return EngineCatalog(classes, scoring=scoring)


def _normalize_element(
    attributes: dict[str, Any],
    element: ElementRef,
    request: LabelNormalizationRequest,
    changes: list[LabelChange],
) -> None:
    original = attributes.get("label")
    if not isinstance(original, str) or request.normalization_strategy == "none":
        return

    strategy = request.normalization_strategy
    if strategy == "lowercase":
        normalized = original.lower()
    else:
        profile = "stemmed" if strategy == "stemming" else "lemmatized"
        normalized = normalize(original, profile, "de")

    if normalized != original:
        attributes["label"] = normalized
        changes.append(LabelChange(element=element, original=original, normalized=normalized))
