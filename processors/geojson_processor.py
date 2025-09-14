import json
import logging
from typing import Dict, Any, List, Optional, Set
from .base_processor import BaseProcessor


class GeoJSONProcessor(BaseProcessor):
    """Processor for GeoJSON files."""
    
    def analyze_content(self) -> Dict[str, Any]:
        """Analyze GeoJSON file and return metadata."""
        try:
            with open(self.file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            analysis = {
                'type': data.get('type', 'unknown'),
                'is_valid_geojson': False,
                'geometry_types': set(),
                'feature_count': 0,
                'properties': set(),
                'has_crs': 'crs' in data
            }
            
            if data.get('type') == 'FeatureCollection':
                analysis['is_valid_geojson'] = True
                features = data.get('features', [])
                analysis['feature_count'] = len(features)
                
                # Analyze features
                for feature in features[:100]:  # Limit analysis to first 100 features
                    if feature.get('geometry'):
                        geom_type = feature['geometry'].get('type')
                        if geom_type:
                            analysis['geometry_types'].add(geom_type)
                    
                    if feature.get('properties'):
                        analysis['properties'].update(feature['properties'].keys())
                        
            elif data.get('type') == 'Feature':
                analysis['is_valid_geojson'] = True
                analysis['feature_count'] = 1
                if data.get('geometry'):
                    analysis['geometry_types'].add(data['geometry'].get('type'))
                if data.get('properties'):
                    analysis['properties'].update(data['properties'].keys())
                    
            elif data.get('type') in ['Point', 'LineString', 'Polygon', 'MultiPoint', 'MultiLineString', 'MultiPolygon', 'GeometryCollection']:
                analysis['is_valid_geojson'] = True
                analysis['geometry_types'].add(data.get('type'))
                analysis['feature_count'] = 1
            
            # Convert sets to lists for JSON serialization
            analysis['geometry_types'] = list(analysis['geometry_types'])
            analysis['properties'] = list(analysis['properties'])[:20]  # Limit to first 20 properties
            
            return analysis
            
        except json.JSONDecodeError as e:
            logging.error(f"Invalid JSON in GeoJSON {self.file_path}: {e}")
            return {'error': f'Invalid JSON: {str(e)}'}
        except Exception as e:
            logging.error(f"Error analyzing GeoJSON {self.file_path}: {e}")
            return {'error': str(e)}
    
    def get_resource_description(self) -> str:
        """Generate description for GeoJSON resource."""
        analysis = self.analyze_content()
        
        if 'error' in analysis:
            return f"GeoJSON file: {self.file_name} (analysis failed: {analysis['error']})"
        
        if not analysis.get('is_valid_geojson'):
            return f"GeoJSON file: {self.file_name} (invalid or unrecognized GeoJSON format)"
        
        description_parts = [
            f"GeoJSON {analysis.get('type', 'data')}"
        ]
        
        feature_count = analysis.get('feature_count', 0)
        if feature_count > 0:
            description_parts.append(f"containing {feature_count} feature{'s' if feature_count != 1 else ''}")
        
        geometry_types = analysis.get('geometry_types', [])
        if geometry_types:
            if len(geometry_types) == 1:
                description_parts.append(f"with {geometry_types[0]} geometries")
            else:
                description_parts.append(f"with mixed geometries: {', '.join(geometry_types)}")
        
        properties = analysis.get('properties', [])
        if properties:
            if len(properties) <= 5:
                description_parts.append(f"Properties: {', '.join(properties)}")
            else:
                description_parts.append(f"Key properties include: {', '.join(properties[:5])}")
        
        if analysis.get('has_crs'):
            description_parts.append("includes CRS information")
            
        return ". ".join(description_parts) + "."