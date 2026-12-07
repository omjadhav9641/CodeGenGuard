from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Tuple


class CodeParser(ABC):
    """Abstract multi-language source code parser interface."""

    @abstractmethod
    def supported_extensions(self) -> Tuple[str, ...]:
        """Return tuple of supported lowercase file extensions (e.g. ('.py',))."""

    @abstractmethod
    def parse_file(self, file_path: Path, rel_path: str) -> Dict[str, Any]:
        """
        Parse a single source file and return normalized metrics + structural metadata:
        {
          file, language, loc, num_functions, num_classes, num_imports,
          cc_avg, cc_max, functions, classes, imports, parse_failed, error
        }
        """

    @abstractmethod
    def extract_chunks(self, file_path: Path, rel_path: str) -> List[Dict[str, Any]]:
        """Extract RAG knowledge chunks (code_class, code_function, code_module)."""
