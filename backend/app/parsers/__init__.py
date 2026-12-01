"""
app/parsers package initialization.
Exports all parsers, the base interface, and the parser registry.
"""
from app.parsers.base import BaseParser, ParsingResult
from app.parsers.csv_parser import CSVParser
from app.parsers.edi_parser import EDIDelimiters, EDIParser, EDISegment
from app.parsers.json_parser import JSONParser
from app.parsers.xml_parser import XMLParser
from app.parsers.registry import ParserRegistry, parser_registry

__all__ = [
    "BaseParser",
    "ParsingResult",
    "XMLParser",
    "CSVParser",
    "JSONParser",
    "EDIParser",
    "EDIDelimiters",
    "EDISegment",
    "ParserRegistry",
    "parser_registry",
]
