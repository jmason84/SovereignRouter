"""Run from the root of the extracted bundle. No network access."""
import ast
import base64
import collections
import json
import pathlib
import re

root = pathlib.Path(__file__).resolve().parents[1]
compose = (root / "deploy/compose.yaml").read_text()
embedded = re.findall(r"b64decode\('([^']+)'\)", compose)
assert len(embedded) == 2
for name, data in zip(("router_ui.py", "discovery.py"), embedded):
    actual = (root / "src" / name).read_bytes()
    assert actual == base64.b64decode(data)
    ast.parse(actual)
report = json.loads((root / "evidence/review.json").read_text())
counts = collections.Counter(m["evidence"] for p in report["providers"] for m in p["models"] if not m["configured"])
assert counts == {"Authenticated listing": 243, "Publicly listed": 1772, "Listing; account scope unverified": 113}
assert len(report["providers"]) == 21
assert all(m["enabled_for_review"] is False for p in report["providers"] for m in p["models"])
print("PASS: both sources match Compose, both parse, 21 providers and 2,128 candidates reconcile")
