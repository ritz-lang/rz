"""Cross-check the compiled counter against the cloned input."""
import json
from pathlib import Path

data = Path("hello.txt").read_bytes()
counts = json.loads(Path("result.json").read_text())
if counts != {"bytes": len(data), "lines": data.count(b"\n")}:
    raise SystemExit(f"wrong counts {counts}")
print("lx-count verified", counts["bytes"], counts["lines"])
