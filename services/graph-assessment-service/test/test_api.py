from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.graph_assessment_service.main import app

client = TestClient(app)


def minimal_graph() -> dict[str, object]:
    return {
        "options": {"type": "directed"},
        "nodes": [{"key": "customer", "attributes": {"type": "entity", "label": "Customer"}}],
        "edges": [],
    }


def empty_graph() -> dict[str, object]:
    return {"options": {"type": "undirected"}, "nodes": [], "edges": []}


def comparison_request() -> dict[str, object]:
    graph = minimal_graph()
    return {
        "notation": {"id": "erd_schlageter", "version": "1.0"},
        "studentSolution": graph,
        "referenceSolutions": [{"referenceId": "reference-1", "graph": graph}],
    }


def test_health_endpoints() -> None:
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/health/live").status_code == 200
    readiness = client.get("/health/ready")
    assert readiness.status_code == 200
    assert readiness.json()["status"] == "ready"
    assert readiness.json()["providers"]["assessment"] is True


def test_readiness_reports_missing_odenet(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("src.graph_assessment_service.main.DATA_DIR", tmp_path)

    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 503


def test_mapping_rejects_unsupported_options() -> None:
    body = {**comparison_request(), "mappingOptions": {"minimumConfidence": 0.9}}

    response = client.post("/v1/mappings", json=body)

    assert response.status_code == 400
    assert response.json()["invalidParams"][0]["name"] == "mappingOptions"


def test_isomorphism_uses_the_integrated_engine() -> None:
    response = client.post("/v1/isomorphism/check", json=comparison_request())

    assert response.status_code == 200
    assert response.json()["data"] == {
        "isomorphic": True,
        "matchedReferenceId": "reference-1",
        "correspondence": None,
    }
    assert response.headers["x-request-id"]


def test_equal_graph_has_zero_edit_distance() -> None:
    response = client.post("/v1/edit-distance", json=comparison_request())

    assert response.status_code == 200
    assert response.json()["data"] == {
        "referenceId": "reference-1",
        "distance": 0,
        "exact": True,
        "operations": [],
    }


@pytest.mark.parametrize("parallel", [False, True])
def test_edge_correction_requires_an_unambiguous_edge_key(parallel: bool) -> None:
    student = {
        "nodes": [
            {"key": "person", "attributes": {"type": "entity", "label": "Person"}},
            {"key": "knows", "attributes": {"type": "relationship", "label": "kennt"}},
        ],
        "edges": [
            {"key": "wrong", "source": "person", "target": "knows", "attributes": {"cardinality": ["1", ""]}},
        ],
    }
    reference = {
        **student,
        "edges": [
            {"key": "expected", "source": "person", "target": "knows", "attributes": {"cardinality": ["n", ""]}},
        ],
    }
    if parallel:
        extra = {"key": "unchanged", "source": "person", "target": "knows", "attributes": {"cardinality": ["1", ""]}}
        student["edges"].append(extra)
        reference["edges"].append(extra)
    body = {"studentSolution": student, "referenceSolutions": [{"referenceId": "ref", "graph": reference}]}
    response = client.post("/v1/edit-distance", json=body)
    if parallel:
        assert response.status_code == 501
        return
    assert response.status_code == 200
    result = response.json()["data"]
    assert result["distance"] == 1
    assert result["exact"] is False
    (operation,) = result["operations"]
    assert operation["type"] == "edgeAttributeUpdate"
    assert operation["studentElement"]["id"] == "wrong"
    assert operation["after"]["properties"] == {"cardinality": ["n", ""]}


def test_isomorphism_rejects_requested_label_comparison() -> None:
    student = minimal_graph()
    reference = {"nodes": [{"key": "customer", "attributes": {"type": "entity", "label": "Kunde"}}]}
    body = {"studentSolution": student, "referenceSolutions": [{"referenceId": "ref", "graph": reference}]}
    default = client.post("/v1/isomorphism/check", json=body)
    explicit = client.post("/v1/isomorphism/check", json={**body, "mappingOptions": {"compareLabels": True}})
    assert default.status_code == 200
    assert default.json()["data"]["isomorphic"] is True
    assert explicit.status_code == 400


def test_unknown_registered_notation_returns_a_client_error() -> None:
    response = client.post("/v1/isomorphism/check", json={**comparison_request(), "notation": {"id": "erd_unknown"}})

    assert response.status_code == 400
    assert response.json()["invalidParams"][0]["name"] == "notation.id"


def test_missing_node_produces_an_executable_edit_operation() -> None:
    body = comparison_request()
    body["studentSolution"] = empty_graph()

    response = client.post("/v1/edit-distance", json=body)

    assert response.status_code == 200
    result = response.json()["data"]
    assert result["distance"] == 1
    assert result["exact"] is False
    assert result["operations"][0]["type"] == "nodeInsert"
    assert result["operations"][0]["studentElement"] is None
    assert result["operations"][0]["referenceElement"] == {"kind": "node", "id": "customer"}
    assert result["operations"][0]["after"]["key"] == "customer"


def test_country_code_is_accepted_as_a_legacy_locale_alias() -> None:
    body = comparison_request()
    body["countryCode"] = "de-DE"

    response = client.post("/v1/edit-distance", json=body)

    assert response.status_code == 200


def test_mapping_returns_the_engine_pair() -> None:
    response = client.post("/v1/mappings", json=comparison_request())

    assert response.status_code == 200
    mapping = response.json()["data"]
    assert mapping["referenceId"] == "reference-1"
    assert mapping["score"] == 1.0
    assert mapping["entries"][0]["studentElement"] == {"kind": "node", "id": "customer"}


def test_catalogue_feedback_uses_the_registered_erd_catalogue() -> None:
    body = comparison_request()
    body["studentSolution"] = empty_graph()
    body["catalogue"] = {
        "id": "erd_schlageter",
        "version": "1.0",
        "notationId": "erd_schlageter",
    }
    body["proximityStrategy"] = "editDistance"

    response = client.post("/v1/feedback/catalogue", json=body)

    assert response.status_code == 200
    result = response.json()["data"]
    assert result["referenceId"] == "reference-1"
    assert result["feedback"]
    assert result["feedback"][0]["errorClassId"].startswith("erd:")


def test_catalogue_feedback_accepts_inline_templates_and_deductions() -> None:
    body = comparison_request()
    body["studentSolution"] = minimal_graph()
    reference = body["referenceSolutions"]
    assert isinstance(reference, list)
    reference_graph = reference[0]["graph"]
    assert isinstance(reference_graph, dict)
    reference_nodes = reference_graph["nodes"]
    assert isinstance(reference_nodes, list)
    reference_nodes.append({"key": "car", "attributes": {"type": "entity", "label": "Car"}})
    body["catalogue"] = {
        "id": "course-catalogue",
        "version": "1.0",
        "notationId": "erd_schlageter",
        "maximumPoints": 10,
        "entries": [
            {
                "errorClassId": "entity_missing",
                "title": "Missing entity",
                "detection": "pattern",
                "feedbackTemplates": {"de": "Eine Entität fehlt."},
                "pointDeduction": 2,
            }
        ],
    }
    body["proximityStrategy"] = "minimalPointDeduction"

    response = client.post("/v1/feedback/catalogue", json=body)

    assert response.status_code == 200
    result = response.json()["data"]
    assert result["feedback"][0]["feedbackText"] == "Eine Entität fehlt."
    assert result["feedback"][0]["errorClassId"] == "erd:entity_missing"
    assert result["suggestedPoints"] == 8


def test_notation_validation_calls_the_engine() -> None:
    body = {
        "notation": {"id": "erd_schlageter", "version": "1.0"},
        "diagram": {
            "nodes": [
                {"key": "a", "attributes": {"type": "entity", "label": "A"}},
                {"key": "b", "attributes": {"type": "entity", "label": "B"}},
            ],
            "edges": [{"key": "edge-1", "source": "a", "target": "b", "attributes": {}}],
        },
    }

    response = client.post("/v1/notations/validate", json=body)

    assert response.status_code == 200
    result = response.json()["data"]
    assert result["valid"] is False
    assert result["errors"][0]["code"] == "edge_not_allowed"


def test_unknown_fields_are_rejected() -> None:
    body = comparison_request()
    body["unexpected"] = True

    response = client.post("/v1/isomorphism/check", json=body)

    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/problem+json")


def test_reference_solution_is_required() -> None:
    body = comparison_request()
    body["referenceSolutions"] = []

    response = client.post("/v1/isomorphism/check", json=body)

    assert response.status_code == 400


def test_edges_must_reference_existing_nodes() -> None:
    body = comparison_request()
    student_solution = body["studentSolution"]
    assert isinstance(student_solution, dict)
    student_solution["edges"] = [
        {
            "key": "invalid-edge",
            "source": "customer",
            "target": "missing-node",
            "attributes": {},
        }
    ]

    response = client.post("/v1/isomorphism/check", json=body)

    assert response.status_code == 400
    assert "existing nodes" in response.json()["invalidParams"][0]["reason"]


def test_non_erd_notation_is_rejected() -> None:
    body = comparison_request()
    body["notation"] = {"id": "bpmn", "version": "1.0"}

    response = client.post("/v1/isomorphism/check", json=body)

    assert response.status_code == 400
    assert response.json()["code"] == "REQUEST_VALIDATION_FAILED"


def test_openapi_contains_all_public_routes() -> None:
    paths = client.get("/openapi.json").json()["paths"]
    expected = {
        "/health",
        "/health/live",
        "/health/ready",
        "/v1/isomorphism/check",
        "/v1/edit-distance",
        "/v1/mappings",
        "/v1/feedback/catalogue",
        "/v1/feedback/llm",
        "/v1/labels/normalize",
        "/v1/notations/validate",
        "/v1/notations/transform",
    }

    assert expected <= set(paths)
    assessment_responses = paths["/v1/isomorphism/check"]["post"]["responses"]
    assert "400" in assessment_responses
    assert "422" not in assessment_responses
    responses = paths["/v1/feedback/llm"]["post"]["responses"]
    unavailable = client.post("/v1/feedback/llm", json={**comparison_request(), "prompt": "Give feedback"})
    assert unavailable.status_code == 501
    assert unavailable.headers["content-type"] in responses["501"]["content"]
