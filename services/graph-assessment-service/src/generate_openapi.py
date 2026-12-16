from __future__ import annotations

import json
from pathlib import Path

from src.graph_assessment_service.main import app


def main() -> None:
    service_root = Path(__file__).parent.parent
    output = service_root / "graph-assessment-service.openapi.json"
    output.write_text(json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"OpenAPI spec written to {output}")


if __name__ == "__main__":
    main()
