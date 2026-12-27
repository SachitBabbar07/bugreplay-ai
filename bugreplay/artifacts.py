"""File-level checkpoint writes within a new, single-writer artifact directory."""

from pathlib import Path


def write_checkpoint(path: Path, content: str) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    try:
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
