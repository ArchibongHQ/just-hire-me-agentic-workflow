"""Data contract classification guard (phase 5).

Every field that can leave the machine, or be shown on a board,
carries exactly one class: public, internal, personal, or secret.
The guard fails when a field is unclassified, carries two classes
at once, or uses a class outside the contract. It is built to run
in CI: ``python3 -m jaw_platform.data_contract contract.json``
exits 1 on any violation, with the planted-overlap case covered
by the guard tests.
"""

from __future__ import annotations

import json
import sys

CLASSES = ("public", "internal", "personal", "secret")

# Field classes for the tracker and profile shapes. Extend by
# classifying the new field here first; unclassified fails closed.
DEFAULT_CONTRACT = {
    "company": "public", "position_title": "public",
    "apply_url": "public", "source": "public",
    "status": "internal", "fit_score": "internal",
    "assessment_json": "internal", "notes": "internal",
    "salary_normalised": "personal", "contacts_json": "personal",
    "full_name": "personal", "email": "personal", "phone": "personal",
    "master_resume_text": "personal",
    "api_key": "secret", "password": "secret", "token": "secret",
    "cookie": "secret",
}


def validate_contract(contract: dict) -> list[str]:
    errors = []
    for field_name, value in sorted(contract.items()):
        classes = value if isinstance(value, (list, tuple)) else [value]
        if len(set(classes)) > 1:
            errors.append(
                f"field {field_name!r} has overlapping classes "
                f"{sorted(set(classes))}; exactly one class is allowed")
        for cls in classes:
            if cls not in CLASSES:
                errors.append(
                    f"field {field_name!r} uses unknown class {cls!r}")
    return errors


def check_fields(contract: dict, fields: list[str]) -> list[str]:
    return [f"field {name!r} is unclassified; classify it before use"
            for name in fields if name not in contract]


def guard(contract: dict, fields: list[str] | None = None) -> tuple[bool, list[str]]:
    errors = validate_contract(contract)
    if fields:
        errors += check_fields(contract, fields)
    return (not errors, errors)


def class_of(contract: dict, field_name: str) -> str:
    value = contract.get(field_name)
    if isinstance(value, (list, tuple)):
        return value[0] if value else "secret"
    return value or "secret"  # unclassified fails closed as secret


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        with open(argv[0], encoding="utf-8") as handle:
            contract = json.load(handle)
    else:
        contract = DEFAULT_CONTRACT
    ok, errors = guard(contract)
    for error in errors:
        print(f"data contract: {error}")
    print("data contract: ok" if ok else "data contract: FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
