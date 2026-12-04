from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re


class ArchiveService:
    def build_output_path(
        self,
        output_root: Path,
        product_name: str,
        breed_name: str,
        extension: str = ".jpg",
        suffix: str = "",
        sequence_number: int | None = None,
    ) -> Path:
        folder = output_root / product_name if sequence_number is not None else output_root / product_name / breed_name
        folder.mkdir(parents=True, exist_ok=True)
        name_parts = [product_name, breed_name, suffix]
        if sequence_number is not None:
            name_parts.append(f"{sequence_number:03d}")
        file_name = "+".join(_safe_file_part(part) for part in name_parts if str(part).strip())
        file_name = file_name or f"{datetime.now().strftime('%Y%m%d')}-ai模特生成"
        file_name = f"{file_name}{extension}"
        return folder / file_name


def _safe_file_part(value: str) -> str:
    text = str(value).strip()
    text = re.sub(r"[/:\\\\]+", "-", text)
    text = re.sub(r"\\s+", " ", text)
    return text.strip(" .")
