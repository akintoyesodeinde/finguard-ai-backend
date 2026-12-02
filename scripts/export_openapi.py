"""Export canonical OpenAPI 3.1 contract from FastAPI backend."""

from __future__ import annotations

import json
from pathlib import Path

from app.main import app


def main() -> None:
    schema = app.openapi()
    out_path = Path("docs/openapi.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(schema, indent=2), encoding="utf-8")
    print(f"Exported canonical OpenAPI spec with {len(schema.get('paths', {}))} paths to {out_path}")


if __name__ == "__main__":
    main()
