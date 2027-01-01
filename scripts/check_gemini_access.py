#!/usr/bin/env python3
"""Stop a run before its expensive part when the analysis model refuses the key.

Reads the model's catalogue entry with the client of the pipeline. That processes nothing and costs nothing.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    import config
    from integrations.gemini import _get_client
    try:
        _get_client().models.get(model=config.GEMINI_MODEL)
    except Exception as exc:  # noqa: BLE001 - whatever it is, the analysis would meet it too
        print(f"::error::{config.GEMINI_MODEL} cannot be used: {type(exc).__name__}: {str(exc)[:300]}", file=sys.stderr)
        return 1
    print(f"Gemini preflight ok: {config.GEMINI_MODEL}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
