"""
app/parsers/registry.py
───────────────────────
Central registry and factory for selecting format-specific transaction parsers.
"""
from typing import Dict

from app.core.exceptions import BadRequestError
from app.parsers.base import BaseParser
from app.parsers.csv_parser import CSVParser
from app.parsers.edi_parser import EDIParser
from app.parsers.json_parser import JSONParser
from app.parsers.xml_parser import XMLParser


class ParserRegistry:
    """Factory and registry mapping file formats to concrete parser instances."""

    def __init__(self) -> None:
        self._parsers: Dict[str, BaseParser] = {
            "XML": XMLParser(),
            "CSV": CSVParser(),
            "JSON": JSONParser(),
            "EDI": EDIParser(),
        }

    def register_parser(self, format_name: str, parser: BaseParser) -> None:
        """Registers a new parser in the registry."""
        self._parsers[format_name.strip().upper()] = parser

    def get_parser(self, file_format: str) -> BaseParser:
        """
        Retrieves the parser for the specified format.
        Raises BadRequestError if the format is unsupported.
        """
        fmt = (file_format or "").strip().upper()
        parser = self._parsers.get(fmt)
        if not parser:
            supported = ", ".join(sorted(self._parsers.keys()))
            raise BadRequestError(
                f"Unsupported file format '{fmt}' for parsing. Supported formats: {supported}."
            )
        return parser

    def is_supported(self, file_format: str) -> bool:
        """Returns True if the format is registered and supported."""
        return (file_format or "").strip().upper() in self._parsers


# Singleton registry instance
parser_registry = ParserRegistry()
