"""Set the Home Assistant manifest version in the release checkout."""

import json
from pathlib import Path
import re
import sys

MANIFEST = Path("custom_components/xiaoling_mcp/manifest.json")


def prepare_release(version: str) -> None:
    """Require a plain three-part release number and preserve other fields."""
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
        raise SystemExit("Use a version such as 0.2.3 without a v prefix")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    manifest["version"] = version
    MANIFEST.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    prepare_release(sys.argv[1])
