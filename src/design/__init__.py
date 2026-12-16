"""Modular AI design integration package (Google Stitch MCP + local Pillow fallbacks)."""

from src.design.stitch_client import (
    BaseDesignClient,
    DesignAssetType,
    DesignSpec,
    GeneratedDesign,
    StitchDesignClient,
)

__all__ = [
    "BaseDesignClient",
    "DesignAssetType",
    "DesignSpec",
    "GeneratedDesign",
    "StitchDesignClient",
]
