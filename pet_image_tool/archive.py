from __future__ import annotations

from datetime import datetime
from pathlib import Path


class ArchiveService:
    def build_output_path(
        self,
        output_root: Path,
        product_name: str,
        breed_name: str,
        extension: str = ".png",
        suffix: str = "",
    ) -> Path:
        folder = output_root / product_name / breed_name
        folder.mkdir(parents=True, exist_ok=True)
        file_name = f"{datetime.now().strftime('%Y%m%d')}-ai模特生成"
        if suffix:
            file_name = f"{file_name}-{suffix}"
        file_name = f"{file_name}{extension}"
        return folder / file_name
