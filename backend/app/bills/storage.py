"""File storage abstraction for uploaded invoice PDFs and images."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol


class FileStore(Protocol):
    def save(self, org_id: str, document_id: str, ext: str, data: bytes) -> str: ...
    def read(self, file_path: str) -> bytes: ...
    def delete(self, file_path: str) -> None: ...


class LocalFileStore:
    """Stores uploaded originals under `<root>/<org_id>/<document_id>/original.<ext>`."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def _resolve_safe(self, rel_path: str) -> Path:
        target = (self.root / rel_path).resolve()
        if target != self.root and self.root not in target.parents:
            raise ValueError("Unsafe storage path")
        return target

    def save(self, org_id: str, document_id: str, ext: str, data: bytes) -> str:
        clean_ext = ext.lstrip(".").lower() or "bin"
        rel = f"{org_id}/{document_id}/original.{clean_ext}"
        dest = self._resolve_safe(rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return rel

    def read(self, file_path: str) -> bytes:
        target = self._resolve_safe(file_path)
        if not target.is_file():
            raise FileNotFoundError(file_path)
        return target.read_bytes()

    def delete(self, file_path: str) -> None:
        target = self._resolve_safe(file_path)
        if target.is_file():
            target.unlink()
