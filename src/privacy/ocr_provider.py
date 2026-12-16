"""Shared cross-platform OCR provider abstraction for privacy scanning and zone detection.

Supports Windows Native OCR (`Windows.Media.Ocr`), fast Tesseract CLI / `pytesseract`
for Linux/GitHub Actions runners, and `easyocr` as a fallback.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
import json
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Dict, List, Optional

from src.logging_config import get_logger

logger = get_logger(component="UnifiedOCRProvider")


class BaseOCRProvider(ABC):
    """Abstract interface for batch image OCR providers."""

    @abstractmethod
    def extract_text_batch(
        self,
        image_paths: List[Path],
        timeout_seconds: int = 30,
    ) -> Dict[str, str]:
        """Extract text from a batch of image paths.

        Args:
            image_paths: Image file paths to process.
            timeout_seconds: Per-chunk / per-command timeout in seconds.

        Returns:
            Mapping of resolved absolute path strings to extracted text strings.
        """


class UnifiedOCRProvider(BaseOCRProvider):
    """Cross-platform batch OCR provider with automatic backend selection and fallbacks."""

    def __init__(
        self,
        preferred_backend: str = "auto",
        max_workers: int = 4,
        chunk_size: int = 20,
    ):
        self.preferred_backend = preferred_backend
        self.max_workers = max(1, int(max_workers))
        self.chunk_size = max(1, int(chunk_size))
        self._windows_script = Path(__file__).parent / "windows_ocr.ps1"

    def extract_text_batch(
        self,
        image_paths: List[Path],
        timeout_seconds: int = 30,
    ) -> Dict[str, str]:
        """Run OCR across all valid images using the best available platform backend."""
        valid_paths = [Path(p) for p in image_paths if p and Path(p).exists()]
        if not valid_paths:
            return {}

        backends: List[tuple[str, Callable[[List[Path], int], Dict[str, str]]]] = []
        if self.preferred_backend == "windows":
            backends = [("windows", self._run_windows_native_ocr)]
        elif self.preferred_backend == "tesseract":
            backends = [("tesseract", self._run_tesseract_ocr)]
        elif self.preferred_backend == "easyocr":
            backends = [("easyocr", self._run_easyocr)]
        else:
            if platform.system() == "Windows":
                backends.append(("windows", self._run_windows_native_ocr))
            backends.append(("tesseract", self._run_tesseract_ocr))
            backends.append(("easyocr", self._run_easyocr))

        for name, runner in backends:
            try:
                results = runner(valid_paths, timeout_seconds)
                if results:
                    return results
            except Exception as exc:
                logger.warning(
                    "OCR backend execution failed; trying next fallback",
                    extra_data={
                        "operation": "extract_text_batch",
                        "component": f"UnifiedOCRProvider.{name}",
                        "file": str(valid_paths[0]),
                        "root_cause": str(exc),
                        "recovery_action": "fall back to next OCR backend",
                        "status": "degraded",
                    },
                )

        return {}

    def _run_windows_native_ocr(
        self,
        image_paths: List[Path],
        timeout_seconds: int = 30,
    ) -> Dict[str, str]:
        """Run Windows.Media.Ocr in chunks via PowerShell helper script."""
        if platform.system() != "Windows" or not self._windows_script.exists():
            return {}

        merged: Dict[str, str] = {}
        for i in range(0, len(image_paths), self.chunk_size):
            chunk = image_paths[i:i + self.chunk_size]
            tmp_in: Optional[str] = None
            tmp_out: Optional[str] = None
            try:
                with tempfile.NamedTemporaryFile("w", delete=False, suffix=".txt", encoding="utf-8") as tf:
                    tf.write("\n".join(str(p.resolve()) for p in chunk))
                    tmp_in = tf.name
                tmp_out = tmp_in + ".json"

                cmd = [
                    "powershell",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(self._windows_script),
                    "-FileList",
                    tmp_in,
                    "-OutputFile",
                    tmp_out,
                ]
                subprocess.run(cmd, capture_output=True, check=True, timeout=timeout_seconds)
                out_path = Path(tmp_out)
                if out_path.exists():
                    with open(out_path, "r", encoding="utf-8-sig") as f:
                        chunk_data = json.load(f)
                    if isinstance(chunk_data, dict):
                        merged.update({str(k): str(v or "") for k, v in chunk_data.items()})
            except Exception as exc:
                logger.warning(
                    "Windows native OCR chunk failed",
                    extra_data={
                        "operation": "run_windows_native_ocr",
                        "component": "UnifiedOCRProvider",
                        "file": str(chunk[0]) if chunk else "",
                        "root_cause": str(exc),
                        "recovery_action": "skip chunk or fall back to cross-platform OCR",
                        "status": "failed",
                    },
                )
            finally:
                if tmp_in:
                    Path(tmp_in).unlink(missing_ok=True)
                if tmp_out:
                    Path(tmp_out).unlink(missing_ok=True)

        return merged

    def _run_tesseract_ocr(
        self,
        image_paths: List[Path],
        timeout_seconds: int = 30,
    ) -> Dict[str, str]:
        """Run fast parallel OCR via tesseract CLI or pytesseract (Linux/CI default)."""
        tesseract_bin = shutil.which("tesseract")
        if tesseract_bin:
            def _ocr_cli(path: Path) -> tuple[str, str]:
                key = str(path.resolve())
                try:
                    proc = subprocess.run(
                        [tesseract_bin, str(path), "stdout", "--psm", "6"],
                        capture_output=True,
                        text=True,
                        timeout=min(15, max(5, timeout_seconds)),
                        check=False,
                    )
                    if proc.returncode == 0:
                        return key, (proc.stdout or "").strip()
                except Exception as exc:
                    logger.debug(f"Tesseract CLI error on {path.name}: {exc}")
                return key, ""

            with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
                pairs = list(pool.map(_ocr_cli, image_paths))
            return {k: v for k, v in pairs}

        try:
            import pytesseract  # type: ignore
            from PIL import Image

            results: Dict[str, str] = {}
            for path in image_paths:
                key = str(path.resolve())
                with Image.open(path) as img:
                    results[key] = (pytesseract.image_to_string(img) or "").strip()
            return results
        except ImportError:
            return {}
        except Exception as exc:
            logger.warning(
                "Tesseract OCR execution failed",
                extra_data={
                    "operation": "run_tesseract_ocr",
                    "component": "UnifiedOCRProvider",
                    "file": str(image_paths[0]),
                    "root_cause": str(exc),
                    "recovery_action": "fall back to EasyOCR if installed",
                    "status": "failed",
                },
            )
            return {}

    def _run_easyocr(
        self,
        image_paths: List[Path],
        timeout_seconds: int = 30,
    ) -> Dict[str, str]:
        """Fallback CPU OCR using easyocr when installed."""
        _ = timeout_seconds
        try:
            import easyocr  # type: ignore

            reader = easyocr.Reader(["en"], gpu=False, verbose=False)
            results: Dict[str, str] = {}
            for path in image_paths:
                res = reader.readtext(str(path), detail=0)
                results[str(path.resolve())] = " ".join(str(x) for x in res)
            return results
        except ImportError:
            return {}
        except Exception as exc:
            logger.warning(
                "EasyOCR fallback failed",
                extra_data={
                    "operation": "run_easyocr",
                    "component": "UnifiedOCRProvider",
                    "file": str(image_paths[0]),
                    "root_cause": str(exc),
                    "recovery_action": "return empty OCR results",
                    "status": "failed",
                },
            )
            return {}
