from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from syncctl.transform.errors import ConversionError


class BuiltinConversionCatalog:
    """Small explicit conversion set for the MVP; unknown conversion names are rejected."""

    def supports(self, conversion_name: str, source_type: str, target_type: str) -> bool:
        normalized = (source_type.upper(), target_type.upper())
        return normalized in {
            ("TEXT", "INTEGER"): conversion_name == "string_to_integer",
            ("VARCHAR", "INTEGER"): conversion_name == "string_to_integer",
            ("TEXT", "DECIMAL"): conversion_name == "string_to_decimal",
            ("VARCHAR", "DECIMAL"): conversion_name == "string_to_decimal",
            ("INTEGER", "DECIMAL"): conversion_name == "integer_to_decimal",
        }

    def convert(self, conversion_name: str, value: Any) -> Any:
        try:
            if conversion_name == "string_to_integer":
                return int(str(value))
            if conversion_name == "string_to_decimal":
                return Decimal(str(value))
            if conversion_name == "integer_to_decimal":
                return Decimal(int(value))
        except (ValueError, InvalidOperation) as error:
            raise ConversionError(f"conversion failed: {conversion_name}") from error
        raise ConversionError(f"unsupported conversion: {conversion_name}")
