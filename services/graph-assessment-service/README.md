# Graph Assessment Service

FastAPI service for assessing ER diagrams against one or more reference solutions.

The service combines the existing ER assessment engine with a public validation and orchestration boundary. The API calls the engine through an application port, keeping the engine data structures separate from the public contract.

The integrated engine supports the registered `erd_schlageter` notation, version `1.0`. The notation defines the graph as an undirected multigraph. Isomorphism compares structure and ignores labels.

The mapping, edit distance and catalogue routes use the engine's default matching rules and bundled OdeNet data. Mapping entries report the engine's label verdict and matching source. LLM feedback and grammar-based transformation currently return HTTP `501`.

## Public interface

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Aggregate service health |
| `GET` | `/health/live` | Container liveness |
| `GET` | `/health/ready` | Readiness of required assessment providers |
| `GET` | `/openapi.json` | OpenAPI 3.1 contract |
| `POST` | `/v1/isomorphism/check` | Check structural equivalence against references |
| `POST` | `/v1/edit-distance` | Calculate distance and executable edit operations |
| `POST` | `/v1/mappings` | Map student elements to reference elements |
| `POST` | `/v1/feedback/catalogue` | Generate deterministic catalogue feedback |
| `POST` | `/v1/feedback/llm` | Future LLM feedback provider |
| `POST` | `/v1/labels/normalize` | Normalize graph labels |
| `POST` | `/v1/notations/validate` | Validate student or reference graphs |
| `POST` | `/v1/notations/transform` | Future grammar-based notation transformation |

Invalid requests use `application/problem+json` and HTTP `400`. A valid request for a capability that has not been connected yet uses HTTP `501`.

Edit operations use the submitted edge keys for updates and deletions. An insertion includes the new student graph key in `after.key`. Apply operations in `sequence` order. Edit distance counts the generated repair operations for the selected reference. The route returns `501` if the engine cannot produce an applicable repair, including ambiguous parallel-edge updates.

## Architecture and dependencies

The REST layer owns validation, transport models, error responses and OpenAPI generation. It calls an `AssessmentProvider` application port. `EngineAssessmentProvider` adapts the public graph representation to the existing NetworkX-based engine and converts engine mappings, operations, feedback and validation results back to public response models.

The integrated provider uses the bundled, versioned ER notation, transformation declarations, error catalogue and German lexical configuration. OdeNet is downloaded and built once during local setup. The generated database is ignored by Git. The Docker build performs the same setup inside the image.

Catalogue feedback accepts the bundled `erd_schlageter` catalogue, version `1.0`, or an inline catalogue. Inline entries supply class names, templates and deductions. For inline templates the service tries the requested locale, its base language, then German. The bundled catalogue and engine-generated text are German.

## Development

Local development requires Python 3.11 or newer and `uv`.

```sh
make prep
make knowledge
make test
make lint
make start
```

`make knowledge` is required once for local development. It downloads OdeNet and builds `src/knowledge/wordnet/data/wn.db`. The file is not committed.

Swagger UI is available at `http://localhost:8080/docs`. The OpenAPI document is available at `http://localhost:8080/openapi.json`.

Generate a local OpenAPI artifact with:

```sh
make generate-openapi
```

## CLI

The CLI sends the same JSON payloads to the REST API and writes the JSON response to standard output.

```sh
graph-assessment isomorphism request.json
graph-assessment edit-distance request.json
graph-assessment health
```

Use `GRAPH_ASSESSMENT_BASE_URL` to target another deployment. The default is `http://127.0.0.1:8080`.

## Docker

```sh
make docker-build
docker compose up --build
```

The container runs as a non-root user and exposes port `8080`.
