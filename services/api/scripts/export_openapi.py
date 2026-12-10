"""Write the OpenAPI document used to generate the TypeScript client."""

import json
import sys
from pathlib import Path

from app.main import create_app

out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("openapi.json")
out.write_text(json.dumps(create_app().openapi(), indent=2) + "\n")
print(f"wrote {out}")
