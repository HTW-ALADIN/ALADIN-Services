IMAGE_NAME  := graph-assessment-service
OPENAPI_OUT := graph-assessment-service.openapi.json
PORT        ?= 8080

.PHONY: prep knowledge build test lint start clean docker-build generate-openapi

prep:
	uv sync

knowledge:
	uv run python -m src.knowledge.wordnet --dir src/knowledge/wordnet/data

build:
	uv build

test:
	uv run pytest

lint:
	uv run ruff check src/graph_assessment_service test/test_api.py test/test_cli.py
	uv run ruff format --check src/graph_assessment_service test/test_api.py test/test_cli.py
	uv run mypy src/graph_assessment_service test/test_api.py test/test_cli.py

start:
	uv run uvicorn src.graph_assessment_service.main:app --reload --port $(PORT)

clean:
	rm -rf .coverage htmlcov/ .mypy_cache/ .pytest_cache/ .ruff_cache/ dist/ $(OPENAPI_OUT)
	find . -type d -name __pycache__ -exec rm -rf {} +

docker-build:
	docker build -t $(IMAGE_NAME) .

generate-openapi:
	uv run python src/generate_openapi.py
