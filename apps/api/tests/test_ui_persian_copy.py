"""UI copy guard: the standalone hamza (U+0654) is not allowed in Persian text.

AGENTS.md section 5: words such as «محاسبه» and «مشاهده» take no ezafe hamza.
The mark is invisible in review, so a repository check keeps it from coming
back through a copy edit.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
UI_ROOTS = (REPO_ROOT / "apps" / "web", REPO_ROOT / "packages" / "ui")
SKIP_PARTS = {"node_modules", ".next", ".turbo", "dist"}


def test_ui_copy_has_no_combining_hamza() -> None:
    offenders: list[str] = []
    for root in UI_ROOTS:
        for path in root.rglob("*.ts*"):
            if SKIP_PARTS.intersection(path.parts):
                continue
            if path.suffix not in {".ts", ".tsx"}:
                continue
            text = path.read_text(encoding="utf-8")
            if "\u0654" in text:
                offenders.append(str(path.relative_to(REPO_ROOT)))

    assert not offenders, f"remove U+0654 from: {offenders}"
