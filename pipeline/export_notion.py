"""Notion-ready export (CSV + JSON + property schema).

One-way export the user can import into Notion by hand. Live sync is
deliberately not implemented here: it needs the user's own Notion
integration token, and this module never asks for or stores one. An
integrator adding live sync should read the token from the platform's
secure credential store at call time and push ``records`` one-way.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from .tracker import TRACKER_FIELDS, expand_tracker_row

_NOTION_TYPES = {"text": "rich_text", "number": "number", "date": "date",
                 "url": "url", "bool": "checkbox", "select": "select",
                 "list": "multi_select"}

# Notion databases need exactly one title property.
TITLE_FIELD = "title"


def notion_property_schema() -> dict:
    schema = {}
    for field in TRACKER_FIELDS:
        name = field["name"]
        schema[name] = {
            "type": "title" if name == TITLE_FIELD
                    else _NOTION_TYPES[field["type"]],
            "description": field["description"],
        }
    return schema


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "; ".join(str(v) for v in value)
    if isinstance(value, bool):
        return "true" if value else "false"
    return value


def notion_ready_export(rows) -> dict:
    """Return {"records", "csv_text", "json_text", "property_schema"}."""
    records = []
    for row in rows or []:
        expanded = expand_tracker_row(row)
        records.append({f["name"]: _cell(expanded.get(f["name"]))
                        for f in TRACKER_FIELDS})
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer,
                            fieldnames=[f["name"] for f in TRACKER_FIELDS])
    writer.writeheader()
    writer.writerows(records)
    schema = notion_property_schema()
    return {
        "records": records,
        "csv_text": buffer.getvalue(),
        "json_text": json.dumps(
            {"property_schema": schema, "records": records}, indent=2),
        "property_schema": schema,
        "live_sync": "not_configured: import the CSV/JSON by hand, or "
                     "supply a user token to a separate sync adapter",
    }


def write_notion_export(rows, directory) -> dict:
    """Write notion_export.csv, notion_export.json, notion_schema.json."""
    export = notion_ready_export(rows)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    paths = {
        "csv": directory / "notion_export.csv",
        "json": directory / "notion_export.json",
        "schema": directory / "notion_schema.json",
    }
    paths["csv"].write_text(export["csv_text"], encoding="utf-8")
    paths["json"].write_text(export["json_text"], encoding="utf-8")
    paths["schema"].write_text(json.dumps(export["property_schema"],
                                          indent=2), encoding="utf-8")
    return {key: str(path) for key, path in paths.items()}
