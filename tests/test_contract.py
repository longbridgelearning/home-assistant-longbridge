"""The integration against Longbridge's API v1 spec (OpenAPI 3.1).

tests/openapi.json is a copy of the spec. Longbridge's own CI runs this file
with LONGBRIDGE_OPENAPI pointing at the spec it is about to ship, so a change
to the API that would break this integration fails there first.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re

from jsonschema import Draft202012Validator
import pytest
from referencing import Registry
from referencing.jsonschema import DRAFT202012

from .test_events import SCHOOL, TRIGGERED
from .test_services import ASSIGNMENT

HERE = Path(__file__).parent
SPEC = json.loads(Path(os.environ.get("LONGBRIDGE_OPENAPI", HERE / "openapi.json")).read_text())
API = (HERE.parent / "custom_components" / "longbridge" / "api.py").read_text()
FIXTURES = HERE / "fixtures"

REGISTRY = Registry().with_resource("urn:spec", DRAFT202012.create_resource(SPEC))


def response_schema(method: str, path: str) -> dict:
    op = SPEC["paths"][path][method.lower()]
    ok = next(v for k, v in op["responses"].items() if k.startswith("2"))
    if "$ref" in ok:
        ok = SPEC["components"]["responses"][ok["$ref"].rsplit("/", 1)[1]]
    return ok["content"]["application/json"]["schema"]


def check(schema: dict, value: object) -> None:
    validator = Draft202012Validator(_rebase(schema), registry=REGISTRY)
    errors = sorted(validator.iter_errors(value), key=lambda e: list(e.path))
    assert not errors, "\n".join(f"{list(e.path)}: {e.message}" for e in errors)


def _rebase(schema: dict) -> dict:
    """Points the spec's local $refs (#/components/…) at the registered spec."""
    return json.loads(json.dumps(schema).replace('"#/', '"urn:spec#/'))


def calls() -> list[tuple[str, str]]:
    """Every (method, path) the client calls, as /v1 path templates."""
    found = re.findall(r'_request\(\s*"(GET|POST)",\s*f?"(/[^"]*)"', API)
    return [(m, "/v1" + re.sub(r"\{[^}]+\}", "{}", p)) for m, p in found]


def spec_paths() -> set[tuple[str, str]]:
    return {
        (m.upper(), re.sub(r"\{[^}]+\}", "{}", p))
        for p, item in SPEC["paths"].items()
        for m in item
        if m != "parameters"
    }


def test_every_call_is_in_the_spec() -> None:
    assert len(calls()) >= 11
    missing = [c for c in calls() if c not in spec_paths()]
    assert not missing, f"the client calls routes the API doesn't have: {missing}"


@pytest.mark.parametrize(
    ("fixture", "method", "path"),
    [
        ("family.json", "GET", "/v1/family"),
        ("summary.json", "GET", "/v1/summary"),
        ("triggers.json", "GET", "/v1/triggers"),
        ("chores.json", "GET", "/v1/chores"),
    ],
)
def test_fixtures_match_the_spec(fixture: str, method: str, path: str) -> None:
    check(response_schema(method, path), json.loads((FIXTURES / fixture).read_text()))


def test_assignment_matches_the_spec() -> None:
    check(response_schema("POST", "/v1/triggers/{id}/fire"), ASSIGNMENT)


def test_events_match_the_spec() -> None:
    schema = response_schema("GET", "/v1/events")
    check(schema, {"events": [SCHOOL, TRIGGERED], "cursor": TRIGGERED["seq"]})
