from abc import ABC, abstractmethod
from pathlib import Path
import logging
from typing import Dict, Any, Optional


class BaseProcessor(ABC):
    """Abstract base class for file processors."""
    
    def __init__(self, file_path: str):
        self.file_path = Path(file_path)
        self.file_name = self.file_path.name
        self.file_stem = self.file_path.stem
        
    @abstractmethod
    def analyze_content(self) -> Dict[str, Any]:
        """Analyze the file and return metadata about its content."""
        pass
        
    @abstractmethod
    def get_resource_description(self) -> str:
        """Generate a description for this resource."""
        pass
        
    def get_basic_info(self) -> Dict[str, Any]:
        """Get basic file information."""
        try:
            stat = self.file_path.stat()
            return {
                'name': self.file_name,
                'format': self.file_path.suffix.upper().lstrip('.'),
                'size': stat.st_size,
                'mimetype': self._get_mimetype()
            }
        except Exception as e:
            logging.error(f"Error getting basic info for {self.file_path}: {e}")
            return {'name': self.file_name, 'format': 'UNKNOWN', 'size': 0}
    
    def _get_mimetype(self) -> str:
        """Get MIME type of the file."""
        extension_map = {
            '.csv': 'text/csv',
            '.json': 'application/json',
            '.geojson': 'application/geo+json',
            '.txt': 'text/plain',
            '.xml': 'application/xml',
            '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            '.pdf': 'application/pdf'
        }
        return extension_map.get(self.file_path.suffix.lower(), 'application/octet-stream')