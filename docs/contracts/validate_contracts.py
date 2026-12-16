"""Offline semantic validation of HotelGenie API and event contracts."""
import json
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator, FormatChecker
from openapi_schema_validator import OAS30Validator
from openapi_spec_validator import validate_spec

ROOT = Path(__file__).resolve().parent
HTTP_METHODS = {"get", "post", "patch", "put", "delete", "head", "options", "trace"}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def validate_openapi():
    specs = {}
    operation_ids = set()
    for name, prefix in (("public", "/api/v1/"), ("internal", "/internal/v1/")):
        filename = f"openapi-{name}.yaml"
        spec = yaml.safe_load((ROOT / filename).read_text(encoding="utf-8"))
        assert spec["openapi"] == "3.0.3"
        validate_spec(spec)
        assert spec["paths"], filename
        count = 0
        for route, item in spec["paths"].items():
            assert route.startswith(prefix), route
            for method in item.keys() & HTTP_METHODS:
                op = item[method]
                assert op["operationId"] not in operation_ids, op["operationId"]
                assert op["tags"] and op["responses"], op["operationId"]
                operation_ids.add(op["operationId"])
                count += 1
        specs[name] = spec
        print(f"PASS OpenAPI 3.0.3 semantic: {filename}; {count} operations")
    public = specs["public"]
    operation = public["paths"]["/api/v1/ai/recommendations"]["post"]
    media = operation["responses"]["200"]["content"]["application/json"]
    OAS30Validator(public, format_checker=OAS30Validator.FORMAT_CHECKER).evolve(
        schema=media["schema"]
    ).validate(media["example"])
    print("PASS OpenAPI example: recommendHotels")
    for filename, model in (("booking-request.json", "BookingRequest"),
                            ("booking-response.json", "Booking")):
        schema = specs["public"]["components"]["schemas"][model]
        OAS30Validator(schema, format_checker=OAS30Validator.FORMAT_CHECKER).validate(
            read_json(ROOT / "examples" / filename)
        )
        print(f"PASS OpenAPI example: {filename}")


def validate_events():
    validators = {}
    for file in sorted((ROOT / "events").glob("*.schema.json")):
        schema = read_json(file)
        Draft202012Validator.check_schema(schema)
        event_type = schema["properties"]["event_type"]["const"]
        assert event_type == file.name.removesuffix(".schema.json") and event_type not in validators
        validators[event_type] = Draft202012Validator(schema, format_checker=FormatChecker())
        print(f"PASS event schema: {file.name}")
    covered = set()
    for file in sorted((ROOT / "examples").glob("*.event.json")):
        example = read_json(file)
        event_type = example["event_type"]
        validators[event_type].validate(example)
        covered.add(event_type)
        print(f"PASS event example: {file.name}")
    assert covered == validators.keys(), "Every event type must have an example"


if __name__ == "__main__":
    validate_openapi()
    validate_events()
