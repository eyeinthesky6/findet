#!/usr/bin/env python3
"""Shared opt-in local OCR for scanned PDFs and photographs of documents.

The OCR stack (`rapidocr-onnxruntime`, Pillow, NumPy and, for PDFs, `pypdfium2`) is never installed
or imported silently. Callers reach this module only after the user opted into `--ocr-trial`, and a
missing package is reported with the exact install command. Every result is unverified text and is
labelled `[TRIAL_OCR]`.
"""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import Any

from finmath import FinDataError, clean_text_cell
from security_guard import validate_safe_input_file
from skill_package import dependency_command

MAX_IMAGE_FRAMES = 50


def _ocr_missing(subject: str, packages: str, exc: BaseException) -> FinDataError:
    requirements = (Path(__file__).resolve().parent.parent / "requirements-ocr-trial.txt").resolve()
    return FinDataError(
        f"[OCR_TRIAL_MISSING] Trial local OCR for {subject} requires {packages} ({exc}). "
        f'After approval, run outside the investigation session: {dependency_command("--with-ocr-trial")} '
        f'(or python -m pip install -r "{requirements}").'
    )


def load_ocr_engine(subject: str, *, needs_pdfium: bool = False) -> Any:
    """Return the RapidOCR engine, or explain exactly which optional packages are missing."""
    try:
        from importlib import import_module

        import_module("numpy")
        from rapidocr_onnxruntime import RapidOCR  # pyright: ignore[reportMissingImports]

        if needs_pdfium:
            import_module("pypdfium2")
    except ImportError as exc:
        packages = (
            "pypdfium2, rapidocr-onnxruntime, pillow, and numpy" if needs_pdfium else "pillow, rapidocr-onnxruntime, and numpy"
        )
        raise _ocr_missing(subject, packages, exc) from exc
    return RapidOCR()


def group_ocr_lines(detected: Any) -> list[tuple[str, float]]:
    """Join OCR boxes that share a visual baseline into one line with its least confident box."""
    ordered = sorted(
        detected,
        key=lambda item: (
            round(min(pt[1] for pt in item[0]) / 14.0),
            min(pt[0] for pt in item[0]),
        ),
    )
    grouped: list[tuple[float, list[tuple[float, str, float]]]] = []
    for box, text, confidence in ordered:
        clean = clean_text_cell(text)
        if not clean:
            continue
        y_top = float(min(pt[1] for pt in box))
        x_left = float(min(pt[0] for pt in box))
        value = float(confidence)
        if grouped and abs(y_top - grouped[-1][0]) <= 12.0:
            grouped[-1][1].append((x_left, clean, value))
        else:
            grouped.append((y_top, [(x_left, clean, value)]))
    lines: list[tuple[str, float]] = []
    for _, spans in grouped:
        spans.sort(key=lambda span: span[0])
        lines.append((" | ".join(span[1] for span in spans), min(span[2] for span in spans)))
    return lines


def ocr_image(engine: Any, image: Any) -> list[tuple[str, float]]:
    """Run the engine on one RGB image and return its text lines."""
    import numpy as np

    detected, _ = engine(np.array(image.convert("RGB")))
    return group_ocr_lines(detected) if detected else []


def ocr_rows(pages: list[list[tuple[str, float]]]) -> list[tuple[int | str, list[str]]]:
    """Return (label, cells) rows with a header: one row per OCR line, labelled by page and line."""
    rows: list[tuple[int | str, list[str]]] = [(1, ["Page", "Line", "Text", "Confidence"])]
    for page_no, lines in enumerate(pages, start=1):
        for line_no, (text, confidence) in enumerate(lines, start=1):
            rows.append((f"p{page_no}-l{line_no}", [str(page_no), str(line_no), text, f"{confidence:.3f}"]))
    return rows


def ocr_notice(pages: list[list[tuple[str, float]]], source: str) -> str:
    """State how many lines were read, from what, with which confidence, and that they are unverified."""
    confidences = [confidence for lines in pages for _, confidence in lines]
    average = sum(confidences) / len(confidences)
    low = sum(1 for confidence in confidences if confidence < 0.80)
    return (
        f"[TRIAL_OCR] Extracted {len(confidences)} line(s) across {len(pages)} page(s) via experimental local CPU OCR "
        f"({source}; avg_confidence={average:.3f}, low_conf_lines(<0.80)={low}). "
        "Review numeric OCR amounts carefully against the source scan before accounting sign-off."
    )


def read_image_ocr_trial(path: Path) -> tuple[str, list[tuple[int | str, list[str]]], str]:
    """OCR a photograph or scan (PNG, JPEG, WEBP, BMP, TIFF) after the user's opt-in.

    Each frame of a multi-page image counts as one page. Images above Pillow's decompression-bomb
    limit and files Pillow cannot decode are refused rather than read partially.
    """
    validate_safe_input_file(path, error_cls=FinDataError)
    engine = load_ocr_engine(f"image '{path.name}'")
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise _ocr_missing(f"image '{path.name}'", "pillow, rapidocr-onnxruntime, and numpy", exc) from exc

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as image:
                frame_count = max(1, min(int(getattr(image, "n_frames", 1)), MAX_IMAGE_FRAMES))
                pages: list[list[tuple[str, float]]] = []
                for index in range(frame_count):
                    image.seek(index)
                    pages.append(ocr_image(engine, ImageOps.exif_transpose(image.convert("RGB"))))
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise FinDataError(
            f"[UNREADABLE_IMAGE] Image '{path.name}' exceeds the {Image.MAX_IMAGE_PIXELS:,}-pixel safety limit. "
            "Downscale a copy before reading it; the original was left untouched."
        ) from exc
    except (OSError, SyntaxError, ValueError) as exc:
        raise FinDataError(
            f"[UNREADABLE_IMAGE] Image '{path.name}' could not be decoded ({type(exc).__name__}: {exc}). "
            "Use a PNG or JPEG copy; HEIC phone photos must be exported as JPEG first."
        ) from exc

    if not any(pages):
        raise FinDataError(
            f"[IMAGE_NO_TEXT] Trial OCR extracted 0 readable lines from '{path.name}'. "
            "Check image clarity or use a clearer scan or a structured export."
        )
    return "image_ocr_trial", ocr_rows(pages), ocr_notice(pages, "pillow + rapidocr-onnxruntime")
