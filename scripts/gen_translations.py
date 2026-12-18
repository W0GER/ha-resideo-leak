"""Generate translations/en.json from strings.json.

Custom integrations do not get [%key:...%] references resolved at runtime, so
they are resolved here against Home Assistant's own strings.json.
Run with the dev venv: .venv/bin/python scripts/gen_translations.py
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

import homeassistant

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / "resideo_leak"
HA_STRINGS = json.loads(
    (Path(homeassistant.__file__).parent / "strings.json").read_text(encoding="utf-8")
)
KEY_RE = re.compile(r"\[%key:([^%]+)%\]")


def _lookup(path: str) -> str:
    node: Any = HA_STRINGS
    for part in path.split("::"):
        node = node[part]
    return str(node)


def _resolve(node: Any) -> Any:
    if isinstance(node, dict):
        return {key: _resolve(value) for key, value in node.items()}
    if isinstance(node, str):
        return KEY_RE.sub(lambda m: _lookup(m.group(1)), node)
    return node


def main() -> None:
    """Write translations/en.json."""
    strings = json.loads((COMPONENT / "strings.json").read_text(encoding="utf-8"))
    out = COMPONENT / "translations" / "en.json"
    out.write_text(
        json.dumps(_resolve(strings), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
