import json
import logging
from typing import Dict, Any, List, Optional
from .base_processor import BaseProcessor


class JSONProcessor(BaseProcessor):
    """Processor for JSON files."""
    
    def analyze_content(self) -> Dict[str, Any]:
        """Analyze JSON file and return metadata."""
        try:
            with open(self.file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            analysis = {
                'data_type': type(data).__name__,
                'is_array': isinstance(data, list),
                'is_object': isinstance(data, dict),
                'size': len(data) if isinstance(data, (list, dict)) else 1
            }
            
            if isinstance(data, list) and data:
                # Analyze array structure
                analysis['array_length'] = len(data)
                first_item = data[0]
                analysis['item_type'] = type(first_item).__name__
                
                if isinstance(first_item, dict):
                    analysis['common_keys'] = list(first_item.keys())
                    analysis['all_items_same_structure'] = all(
                        isinstance(item, dict) and set(item.keys()) == set(first_item.keys()) 
                        for item in data[:10]  # Check first 10 items
                    )
                    
            elif isinstance(data, dict):
                # Analyze object structure
                analysis['top_level_keys'] = list(data.keys())
                analysis['nested_objects'] = sum(1 for v in data.values() if isinstance(v, dict))
                analysis['nested_arrays'] = sum(1 for v in data.values() if isinstance(v, list))
            
            return analysis
            
        except json.JSONDecodeError as e:
            logging.error(f"Invalid JSON in {self.file_path}: {e}")
            return {'error': f'Invalid JSON: {str(e)}'}
        except Exception as e:
            logging.error(f"Error analyzing JSON {self.file_path}: {e}")
            return {'error': str(e)}
    
    def get_resource_description(self) -> str:
        """Generate description for JSON resource."""
        analysis = self.analyze_content()
        
        if 'error' in analysis:
            return f"JSON file: {self.file_name} (analysis failed: {analysis['error']})"
        
        if analysis.get('is_array'):
            description = f"JSON array containing {analysis.get('array_length', 0)} items"
            if analysis.get('item_type') == 'dict' and analysis.get('common_keys'):
                description += f" with fields: {', '.join(analysis['common_keys'][:5])}"
        elif analysis.get('is_object'):
            description = f"JSON object with {len(analysis.get('top_level_keys', []))} main properties"
            if analysis.get('top_level_keys'):
                description += f": {', '.join(analysis['top_level_keys'][:5])}"
        else:
            description = f"JSON file containing {analysis.get('data_type', 'data')}"
            
        return description + "."