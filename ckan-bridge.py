#!/usr/bin/env python3
"""
CKAN Bridge - AI-Powered Dataset Upload Tool

Automatically creates and uploads datasets to CKAN instances using AI to generate
intelligent narratives and descriptions from local file analysis.
"""

import os
import sys
import argparse
import logging
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Any

import requests
from anthropic import Anthropic
from rdflib import Graph, Namespace, URIRef

# Import our modular processors
from processors import CSVProcessor, JSONProcessor, GeoJSONProcessor, BaseProcessor

# Constants
REVIEW_FILE_NAME = "ckan_metadata_review.json"
SUPPORTED_EXTENSIONS = {'.csv', '.json', '.geojson', '.txt', '.xml', '.xlsx', '.pdf', '.rdf', '.ttl', '.n3', '.jsonld'}

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# CLI Arguments
parser = argparse.ArgumentParser(
    description="AI-powered tool to create and manage CKAN datasets from local folders.",
    formatter_class=argparse.RawDescriptionHelpFormatter,
    epilog="""
Examples:
  %(prog)s -d /path/to/data -c https://demo.ckan.org -a your-api-key -o your-org
  %(prog)s -d ./dataset --plan  # Generate review file first
  %(prog)s -d ./dataset --force  # Overwrite existing resources

Environment Variables:
  CKAN_API_KEY     CKAN API key (alternative to -a/--api-key)
  ANTHROPIC_API_KEY Claude API key for narrative generation
    """
)

parser.add_argument('-d', '--directory', required=True,
                   help='Directory containing data files to upload')
parser.add_argument('-c', '--ckan-url', required=True,
                   help='CKAN instance URL (e.g., https://demo.ckan.org)')
parser.add_argument('-a', '--api-key',
                   help='CKAN API key (or set CKAN_API_KEY env var)')
parser.add_argument('-o', '--organization', required=True,
                   help='CKAN organization ID or name')
parser.add_argument('--force', action='store_true',
                   help='Overwrite existing datasets and resources')
parser.add_argument('--plan', action='store_true',
                   help='Generate review file without uploading')
parser.add_argument('--skip-ai', action='store_true',
                   help='Skip AI narrative generation, use basic descriptions')
parser.add_argument('--verbose', '-v', action='store_true',
                   help='Enable verbose logging')

args = parser.parse_args()

# Configure logging level
if args.verbose:
    logging.getLogger().setLevel(logging.DEBUG)

# Get API keys
CKAN_API_KEY = args.api_key or os.getenv("CKAN_API_KEY")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")

if not CKAN_API_KEY:
    logger.error("CKAN API key required. Use -a/--api-key or set CKAN_API_KEY environment variable.")
    sys.exit(1)

if not args.skip_ai and not ANTHROPIC_API_KEY:
    logger.warning("ANTHROPIC_API_KEY not set. Using basic descriptions instead of AI-generated narratives.")
    args.skip_ai = True


# --- CKAN API Helper Classes ---

class CKANAPIError(Exception):
    """Exception for CKAN API errors."""
    pass

class CKANNotFoundError(CKANAPIError):
    """Exception for CKAN resource not found errors."""
    pass

class CKANValidationError(CKANAPIError):
    """Exception for CKAN validation errors."""
    pass

class CKANClient:
    """HTTP client for CKAN API operations."""
    
    def __init__(self, base_url: str, api_key: str):
        self.base_url = base_url.rstrip('/')
        self.api_key = api_key
        self.session = requests.Session()
        self.session.headers.update({
            'Authorization': api_key,
            'User-Agent': 'CKAN-Bridge/1.0'
        })
    
    def _make_request(self, action: str, data: Dict = None, files: Dict = None) -> Dict:
        """Make a request to CKAN API."""
        url = f"{self.base_url}/api/3/action/{action}"
        
        try:
            if files:
                # For file uploads, don't set Content-Type header (requests will set multipart)
                response = self.session.post(url, data=data, files=files)
            else:
                # For regular API calls, send JSON
                response = self.session.post(url, json=data)
            
            # Parse response
            try:
                result = response.json()
            except ValueError:
                logger.error(f"Invalid JSON response from CKAN: {response.text}")
                raise CKANAPIError(f"Invalid response from CKAN API")
            
            # Check for API errors
            if not result.get('success'):
                error_msg = result.get('error', {})
                if isinstance(error_msg, dict):
                    error_details = []
                    for field, messages in error_msg.items():
                        if isinstance(messages, list):
                            error_details.append(f"{field}: {', '.join(messages)}")
                        else:
                            error_details.append(f"{field}: {messages}")
                    error_text = "; ".join(error_details)
                else:
                    error_text = str(error_msg)
                
                if response.status_code == 404:
                    raise CKANNotFoundError(error_text)
                elif response.status_code == 409 or "validation" in error_text.lower():
                    raise CKANValidationError(error_text)
                else:
                    raise CKANAPIError(error_text)
            
            return result['result']
            
        except requests.RequestException as e:
            logger.error(f"HTTP request failed: {e}")
            raise CKANAPIError(f"HTTP request failed: {e}")
    
    def test_connection(self) -> bool:
        """Test connection to CKAN instance."""
        try:
            self._make_request('status_show')
            return True
        except Exception as e:
            logger.error(f"Connection test failed: {e}")
            return False
    
    def get_dataset(self, dataset_id: str) -> Dict:
        """Get dataset by ID or name."""
        return self._make_request('package_show', {'id': dataset_id})
    
    def search_datasets(self, query: str = '*:*', filters: Dict = None) -> Dict:
        """Search for datasets."""
        search_params = {'q': query}
        if filters:
            for key, value in filters.items():
                search_params[f'fq'] = f"{key}:{value}"
        return self._make_request('package_search', search_params)
    
    def check_dataset_exists_by_title(self, title: str) -> Optional[Dict]:
        """Check if a dataset with similar title already exists."""
        try:
            # Search for datasets with similar titles
            search_result = self.search_datasets(f'title:"{title}"')
            if search_result.get('results'):
                return search_result['results'][0]  # Return first match
            return None
        except Exception as e:
            logger.debug(f"Dataset title search failed: {e}")
            return None
    
    def check_resource_exists_by_name(self, dataset_id: str, resource_name: str) -> Optional[str]:
        """Check if a resource with this name exists in the dataset."""
        try:
            dataset = self.get_dataset(dataset_id)
            for resource in dataset.get('resources', []):
                if resource.get('name') == resource_name:
                    return resource.get('id')
            return None
        except Exception as e:
            logger.debug(f"Resource check failed: {e}")
            return None
    
    def create_dataset(self, dataset_data: Dict) -> Dict:
        """Create a new dataset."""
        return self._make_request('package_create', dataset_data)
    
    def update_dataset(self, dataset_data: Dict) -> Dict:
        """Update an existing dataset."""
        return self._make_request('package_update', dataset_data)
    
    def create_resource(self, resource_data: Dict, file_path: Path = None) -> Dict:
        """Create a resource, optionally with file upload."""
        if file_path and file_path.exists():
            with open(file_path, 'rb') as f:
                files = {'upload': (file_path.name, f, 'application/octet-stream')}
                return self._make_request('resource_create', resource_data, files)
        else:
            return self._make_request('resource_create', resource_data)
    
    def update_resource(self, resource_data: Dict, file_path: Path = None) -> Dict:
        """Update a resource, optionally with file upload."""
        if file_path and file_path.exists():
            with open(file_path, 'rb') as f:
                files = {'upload': (file_path.name, f, 'application/octet-stream')}
                return self._make_request('resource_update', resource_data, files)
        else:
            return self._make_request('resource_update', resource_data)


# --- Helper Functions ---

def find_data_files(folder_path: str) -> List[Path]:
    """
    Find all supported data files in the directory.
    
    Args:
        folder_path: Path to directory to search
        
    Returns:
        List of Path objects for supported files
    """
    folder = Path(folder_path)
    if not folder.exists():
        logger.error(f"Directory does not exist: {folder_path}")
        return []
    
    data_files = []
    for file_path in folder.rglob('*'):
        if file_path.is_file() and file_path.suffix.lower() in SUPPORTED_EXTENSIONS:
            # Skip the review file
            if file_path.name != REVIEW_FILE_NAME:
                data_files.append(file_path)
                
    logger.info(f"Found {len(data_files)} data files in {folder_path}")
    return sorted(data_files)


def find_notes_file(folder_path: str) -> Optional[Path]:
    """
    Find notes.txt file for additional context.
    
    Args:
        folder_path: Path to directory to search
        
    Returns:
        Path to notes.txt if found, None otherwise
    """
    folder = Path(folder_path)
    notes_patterns = ['notes.txt', 'README.txt', 'description.txt', 'info.txt']
    
    for pattern in notes_patterns:
        notes_file = folder / pattern
        if notes_file.exists():
            logger.info(f"Found notes file: {notes_file}")
            return notes_file
    
    return None


def find_dcat_files(folder_path: str) -> List[Path]:
    """
    Find DCAT RDF files in the directory.
    
    Args:
        folder_path: Path to directory to search
        
    Returns:
        List of Path objects for DCAT RDF files
    """
    folder = Path(folder_path)
    if not folder.exists():
        logger.error(f"Directory does not exist: {folder_path}")
        return []
    
    dcat_extensions = {'.rdf', '.ttl', '.n3', '.jsonld'}
    dcat_files = []
    
    for file_path in folder.rglob('*'):
        if file_path.is_file() and file_path.suffix.lower() in dcat_extensions:
            # Also check for files that might contain DCAT data
            if any(keyword in file_path.name.lower() for keyword in ['dcat', 'catalog', 'metadata']):
                dcat_files.append(file_path)
            elif file_path.suffix.lower() in dcat_extensions:
                dcat_files.append(file_path)
                
    logger.info(f"Found {len(dcat_files)} potential DCAT files in {folder_path}")
    return sorted(dcat_files)


def parse_dcat_rdf(file_path: Path) -> Dict[str, Any]:
    """
    Parse DCAT RDF file and extract dataset metadata.
    
    Args:
        file_path: Path to DCAT RDF file
        
    Returns:
        Dictionary with parsed DCAT metadata
    """
    try:
        # Define DCAT namespaces
        DCAT = Namespace("http://www.w3.org/ns/dcat#")
        DCTERMS = Namespace("http://purl.org/dc/terms/")
        FOAF = Namespace("http://xmlns.com/foaf/0.1/")
        VCARD = Namespace("http://www.w3.org/2006/vcard/ns#")
        
        # Load and parse RDF graph
        graph = Graph()
        graph.parse(file_path, format='auto')
        
        logger.info(f"Successfully parsed RDF from {file_path.name}, found {len(graph)} triples")
        
        # Extract dataset information
        datasets = []
        
        # Find all datasets in the catalog
        for dataset in graph.subjects(URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type"), DCAT.Dataset):
            dataset_info = {
                'identifier': str(dataset),
                'title': None,
                'description': None,
                'keywords': [],
                'theme': [],
                'publisher': None,
                'contactPoint': None,
                'landingPage': None,
                'distributions': []
            }
            
            # Extract basic metadata
            for title in graph.objects(dataset, DCTERMS.title):
                dataset_info['title'] = str(title)
                
            for desc in graph.objects(dataset, DCTERMS.description):
                dataset_info['description'] = str(desc)
                
            for keyword in graph.objects(dataset, DCAT.keyword):
                dataset_info['keywords'].append(str(keyword))
                
            for theme in graph.objects(dataset, DCAT.theme):
                dataset_info['theme'].append(str(theme))
                
            for publisher in graph.objects(dataset, DCTERMS.publisher):
                dataset_info['publisher'] = str(publisher)
                
            for contact in graph.objects(dataset, DCAT.contactPoint):
                dataset_info['contactPoint'] = str(contact)
                
            for landing in graph.objects(dataset, DCAT.landingPage):
                dataset_info['landingPage'] = str(landing)
            
            # Extract distributions (resources)
            for distribution in graph.objects(dataset, DCAT.distribution):
                dist_info = {
                    'identifier': str(distribution),
                    'title': None,
                    'downloadURL': None,
                    'accessURL': None,
                    'mediaType': None,
                    'format': None,
                    'byteSize': None
                }
                
                for dist_title in graph.objects(distribution, DCTERMS.title):
                    dist_info['title'] = str(dist_title)
                    
                for download_url in graph.objects(distribution, DCAT.downloadURL):
                    dist_info['downloadURL'] = str(download_url)
                    
                for access_url in graph.objects(distribution, DCAT.accessURL):
                    dist_info['accessURL'] = str(access_url)
                    
                for media_type in graph.objects(distribution, DCAT.mediaType):
                    dist_info['mediaType'] = str(media_type)
                    
                for fmt in graph.objects(distribution, DCTERMS.format):
                    dist_info['format'] = str(fmt)
                    
                for size in graph.objects(distribution, DCAT.byteSize):
                    dist_info['byteSize'] = str(size)
                
                dataset_info['distributions'].append(dist_info)
            
            datasets.append(dataset_info)
        
        logger.info(f"Extracted {len(datasets)} datasets from DCAT RDF")
        
        return {
            'source_file': file_path.name,
            'datasets': datasets,
            'total_datasets': len(datasets),
            'rdf_triples': len(graph)
        }
        
    except Exception as e:
        logger.error(f"Failed to parse DCAT RDF file {file_path}: {e}")
        return {
            'source_file': file_path.name,
            'error': str(e),
            'datasets': []
        }


def convert_dcat_to_ckan_metadata(dcat_dataset: Dict[str, Any], folder_name: str) -> Dict[str, Any]:
    """
    Convert DCAT dataset metadata to CKAN format.
    
    Args:
        dcat_dataset: DCAT dataset metadata
        folder_name: Name of the folder (for fallback naming)
        
    Returns:
        CKAN-compatible dataset metadata
    """
    # Create basic CKAN metadata from DCAT
    ckan_metadata = {
        'title': dcat_dataset.get('title', folder_name.replace('_', ' ').replace('-', ' ').title()),
        'notes': dcat_dataset.get('description', 'Dataset imported from DCAT RDF'),
        'tags': [],
        'extras': []
    }
    
    # Convert keywords to tags
    for keyword in dcat_dataset.get('keywords', []):
        ckan_metadata['tags'].append({'name': keyword.lower().replace(' ', '-')})
    
    # Add DCAT-specific extras
    if dcat_dataset.get('identifier'):
        ckan_metadata['extras'].append({'key': 'dcat_identifier', 'value': dcat_dataset['identifier']})
    
    if dcat_dataset.get('publisher'):
        ckan_metadata['extras'].append({'key': 'publisher', 'value': dcat_dataset['publisher']})
    
    if dcat_dataset.get('contactPoint'):
        ckan_metadata['extras'].append({'key': 'contact_point', 'value': dcat_dataset['contactPoint']})
    
    if dcat_dataset.get('landingPage'):
        ckan_metadata['extras'].append({'key': 'landing_page', 'value': dcat_dataset['landingPage']})
    
    if dcat_dataset.get('theme'):
        ckan_metadata['extras'].append({'key': 'themes', 'value': ', '.join(dcat_dataset['theme'])})
    
    # Add source information
    ckan_metadata['extras'].append({'key': 'import_source', 'value': 'DCAT RDF'})
    ckan_metadata['extras'].append({'key': 'dcat_distributions', 'value': str(len(dcat_dataset.get('distributions', [])))})
    
    return ckan_metadata


def get_file_processor(file_path: Path) -> Optional[BaseProcessor]:
    """
    Get appropriate processor for file type.
    
    Args:
        file_path: Path to file
        
    Returns:
        Processor instance or None if unsupported
    """
    extension = file_path.suffix.lower()
    
    processors = {
        '.csv': CSVProcessor,
        '.json': JSONProcessor,
        '.geojson': GeoJSONProcessor
    }
    
    processor_class = processors.get(extension)
    if processor_class:
        return processor_class(str(file_path))
    
    logger.warning(f"No specific processor for {extension}, using basic processor")
    return None


def generate_narrative_with_claude(folder_path: str, data_files: List[Path], notes_content: Optional[str] = None) -> Dict[str, Any]:
    """
    Use Claude AI to generate intelligent dataset narrative and metadata.
    
    Args:
        folder_path: Path to the dataset directory
        data_files: List of data files to analyze
        notes_content: Optional notes file content
        
    Returns:
        Dictionary with dataset metadata
    """
    if args.skip_ai or not ANTHROPIC_API_KEY:
        return generate_basic_metadata(folder_path, data_files, notes_content)
    
    try:
        client = Anthropic(api_key=ANTHROPIC_API_KEY)
        
        # Quick file analysis - just get essential info (headers, filenames)
        file_summaries = []
        failed_files = []
        
        for file_path in data_files[:15]:  # Can handle more files since we're doing less
            try:
                logger.info(f"Extracting headers from: {file_path.name}")
                file_info = {
                    'filename': file_path.name,
                    'type': file_path.suffix.upper().lstrip('.'),
                    'columns': []
                }
                
                # Extract just column headers for CSV files
                if file_path.suffix.lower() == '.csv':
                    try:
                        # Quick header extraction with encoding detection
                        import chardet
                        with open(file_path, 'rb') as f:
                            raw_sample = f.read(1000)
                        encoding = chardet.detect(raw_sample).get('encoding', 'utf-8')
                        
                        with open(file_path, 'r', encoding=encoding, errors='replace') as f:
                            first_line = f.readline().strip()
                            if first_line:
                                # Simple CSV header parsing
                                headers = [h.strip().strip('"\'') for h in first_line.split(',')]
                                file_info['columns'] = headers[:10]  # Limit to first 10 columns
                                file_info['encoding'] = encoding if encoding != 'utf-8' else None
                                
                    except Exception as csv_error:
                        logger.warning(f"Could not extract headers from {file_path.name}: {csv_error}")
                        file_info['error'] = str(csv_error)
                        failed_files.append(file_path.name)
                        
                elif file_path.suffix.lower() in ['.json', '.geojson']:
                    try:
                        # Quick JSON structure peek
                        with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
                            sample = f.read(500)  # Just read first 500 chars
                            if 'FeatureCollection' in sample:
                                file_info['type'] = 'GeoJSON'
                            elif 'features' in sample:
                                file_info['type'] = 'GeoJSON'
                    except:
                        pass  # Not critical
                        
                file_summaries.append(file_info)
                        
            except Exception as e:
                logger.error(f"Failed to process {file_path.name}: {e}")
                failed_files.append(file_path.name)
                continue
        
        if failed_files:
            logger.warning(f"Could not extract headers from {len(failed_files)} files: {', '.join(failed_files)}")
            logger.info(f"Successfully processed {len(file_summaries)} files for metadata generation")
        
        # Build prompt for Claude
        folder_name = Path(folder_path).name
        
        # Serialize the simple file summaries (should not have JSON issues)
        try:
            summaries_json = json.dumps(file_summaries, indent=2, ensure_ascii=False)
        except (TypeError, ValueError) as e:
            logger.warning(f"Failed to serialize file summaries: {e}, using basic version")
            # Ultra-simple fallback
            basic_summaries = []
            for summary in file_summaries:
                basic = {
                    'filename': str(summary.get('filename', 'unknown')),
                    'type': str(summary.get('type', 'unknown')),
                    'columns': summary.get('columns', [])[:5] if summary.get('columns') else []
                }
                basic_summaries.append(basic)
            summaries_json = json.dumps(basic_summaries, indent=2, ensure_ascii=False)
        
        # Build the prompt using string concatenation to avoid f-string issues
        notes_section = f"Notes from dataset creator:\n{notes_content}\n\n" if notes_content else ""
        
        prompt = ("Analyze this dataset and create comprehensive metadata for a CKAN data catalog.\n\n"
                 f"Dataset folder: {folder_name}\n"
                 f"Number of files: {len(data_files)}\n\n"
                 f"{notes_section}"
                 f"File Analysis:\n{summaries_json}\n\n"
                 "Generate a JSON response with:\n"
                 "1. title: Descriptive dataset title\n"
                 "2. notes: Rich markdown description explaining the dataset, its purpose, contents, and potential uses\n"
                 "3. tags: Array of relevant tags (5-10 tags)\n"
                 "4. extras: Array of key-value pairs with additional metadata\n\n"
                 "Focus on making this accessible to data users who want to understand what's in the dataset and how to use it.\n\n"
                 "Response format:\n"
                 "```json\n"
                 "{\n"
                 '  "title": "...",\n'
                 '  "notes": "...",\n'
                 '  "tags": [{"name": "tag1"}, {"name": "tag2"}],\n'
                 '  "extras": [{"key": "key1", "value": "value1"}]\n'
                 "}\n"
                 "```")
        
        logger.info("Generating AI-powered dataset narrative...")
        message = client.messages.create(
            model="claude-3-haiku-20240307",
            max_tokens=2000,
            messages=[{"role": "user", "content": prompt}]
        )
        
        response_text = message.content[0].text
        
        # Extract JSON from response
        json_match = re.search(r'```json\s*\n(.*?)\n```', response_text, re.DOTALL)
        if json_match:
            metadata = json.loads(json_match.group(1))
        else:
            # Try to parse the entire response as JSON
            metadata = json.loads(response_text)
        
        logger.info("Successfully generated AI narrative")
        return metadata
        
    except Exception as e:
        logger.error(f"Error generating Claude narrative: {e}")
        logger.info("Falling back to basic metadata generation")
        return generate_basic_metadata(folder_path, data_files, notes_content)


def generate_basic_metadata(folder_path: str, data_files: List[Path], notes_content: Optional[str] = None) -> Dict[str, Any]:
    """
    Generate basic metadata without AI.
    
    Args:
        folder_path: Path to the dataset directory
        data_files: List of data files
        notes_content: Optional notes content
        
    Returns:
        Basic metadata dictionary
    """
    folder_name = Path(folder_path).name
    
    # Create basic title
    title = folder_name.replace('_', ' ').replace('-', ' ').title()
    
    # Create basic description
    file_types = {}
    problematic_files = []
    
    for file_path in data_files:
        ext = file_path.suffix.lower()
        file_types[ext] = file_types.get(ext, 0) + 1
        
        # Check if this file might have encoding issues
        if ext == '.csv':
            try:
                processor = get_file_processor(file_path)
                if processor:
                    analysis = processor.analyze_content()
                    if analysis.get('analysis_failed'):
                        problematic_files.append(file_path.name)
            except:
                problematic_files.append(file_path.name)
    
    description_parts = [f"Dataset containing {len(data_files)} files"]
    
    if file_types:
        type_descriptions = [f"{count} {ext[1:].upper()} file{'s' if count > 1 else ''}" 
                           for ext, count in file_types.items()]
        description_parts.append(f"File types: {', '.join(type_descriptions)}")
    
    if notes_content:
        description_parts.append(f"\n\nAdditional information:\n{notes_content}")
    
    description = ". ".join(description_parts[:2]) + "."
    if notes_content:
        description += f"\n\nAdditional information:\n{notes_content}"
    
    if problematic_files:
        description += f"\n\nNote: {len(problematic_files)} files have encoding issues and may need cleaning before upload."
    
    # Generate basic tags
    tags = [{"name": "dataset"}]
    for ext in file_types.keys():
        tags.append({"name": ext[1:].lower()})
    
    return {
        "title": title,
        "notes": description,
        "tags": tags,
        "extras": [
            {"key": "file_count", "value": str(len(data_files))},
            {"key": "source_folder", "value": folder_name}
        ]
    }


def sanitize_name(name: str) -> str:
    """
    Sanitize name for CKAN (lowercase, alphanumeric, hyphens, underscores only).
    
    Args:
        name: Original name
        
    Returns:
        Sanitized name suitable for CKAN
    """
    # Replace spaces and special chars with hyphens
    sanitized = re.sub(r'[^a-zA-Z0-9_-]', '-', name.lower())
    # Remove consecutive hyphens
    sanitized = re.sub(r'-+', '-', sanitized)
    # Remove leading/trailing hyphens
    sanitized = sanitized.strip('-')
    return sanitized


def upload_resource_to_ckan(ckan: CKANClient, dataset_id: str, file_path: Path, 
                          existing_resources: Dict[str, str]) -> bool:
    """
    Upload or update a resource in CKAN.
    
    Args:
        ckan: CKAN API client
        dataset_id: ID of the dataset
        file_path: Path to file to upload
        existing_resources: Dict mapping resource names to IDs
        
    Returns:
        True if successful, False otherwise
    """
    try:
        resource_name = file_path.name
        processor = get_file_processor(file_path)
        
        resource_data = {
            'name': resource_name,
            'description': processor.get_resource_description() if processor else f"Data file: {resource_name}",
            'format': file_path.suffix.upper().lstrip('.'),
        }
        
        if resource_name in existing_resources:
            if args.force:
                logger.info(f"Updating existing resource: {resource_name}")
                resource_data['id'] = existing_resources[resource_name]
                ckan.update_resource(resource_data, file_path)
            else:
                logger.info(f"Resource {resource_name} already exists. Use --force to overwrite.")
                return False
        else:
            logger.info(f"Uploading new resource: {resource_name}")
            resource_data['package_id'] = dataset_id
            ckan.create_resource(resource_data, file_path)
        
        return True
        
    except Exception as e:
        logger.error(f"Error uploading resource {file_path.name}: {e}")
        return False


# Main Execution Logic
def main():
    """Main execution function."""
    try:
        folder_path = Path(args.directory).resolve()
        if not folder_path.exists():
            logger.error(f"Directory does not exist: {folder_path}")
            sys.exit(1)
            
        review_file_path = folder_path / REVIEW_FILE_NAME

        # Step 1: Check for existing review file
        if review_file_path.exists() and not args.plan:
            logger.info(f"Review file '{REVIEW_FILE_NAME}' found. Using its contents.")
            with open(review_file_path, 'r', encoding='utf-8') as f:
                dataset_metadata = json.load(f)
        else:
            # Step 2: Generate new metadata
            logger.info("Analyzing directory and generating metadata...")
            
            # Check for DCAT files automatically
            dcat_metadata = None
            dcat_files = find_dcat_files(str(folder_path))
            if dcat_files:
                logger.info(f"Found {len(dcat_files)} DCAT RDF files, processing for metadata import")
                # Parse the first DCAT file found
                dcat_result = parse_dcat_rdf(dcat_files[0])
                if dcat_result.get('datasets'):
                    dcat_metadata = dcat_result
                    logger.info(f"Successfully parsed DCAT metadata with {len(dcat_result['datasets'])} datasets")
                else:
                    logger.warning("DCAT file found but no datasets extracted, falling back to normal processing")
            
            # Find data files
            data_files = find_data_files(str(folder_path))
            if not data_files and not dcat_metadata:
                logger.error("No supported data files or DCAT metadata found in directory.")
                sys.exit(1)
            
            # Read notes file if present
            notes_content = None
            notes_file = find_notes_file(str(folder_path))
            if notes_file:
                try:
                    with open(notes_file, 'r', encoding='utf-8') as f:
                        notes_content = f.read().strip()
                except Exception as e:
                    logger.warning(f"Could not read notes file: {e}")
            
            # Generate metadata - use DCAT if available, otherwise AI/basic method
            if dcat_metadata and dcat_metadata.get('datasets'):
                # Use DCAT metadata for the first dataset
                first_dcat_dataset = dcat_metadata['datasets'][0]
                dataset_metadata = convert_dcat_to_ckan_metadata(first_dcat_dataset, folder_path.name)
                logger.info(f"Using DCAT metadata for dataset: {dataset_metadata.get('title', 'Untitled')}")
                
                # Enhance with notes if available
                if notes_content:
                    existing_notes = dataset_metadata.get('notes', '')
                    dataset_metadata['notes'] = f"{existing_notes}\n\nAdditional Information:\n{notes_content}"
                    
            else:
                # Use AI or basic method as fallback
                dataset_metadata = generate_narrative_with_claude(str(folder_path), data_files, notes_content)
            
            # Set dataset name and organization
            dataset_name = sanitize_name(folder_path.name)
            dataset_metadata['name'] = dataset_name
            dataset_metadata['owner_org'] = args.organization
            
            # Save review file if in plan mode
            if args.plan:
                logger.info(f"PLAN MODE: Generating review file '{REVIEW_FILE_NAME}'")
                logger.info("Please review and edit the file before running without --plan")
                
                with open(review_file_path, 'w', encoding='utf-8') as f:
                    json.dump(dataset_metadata, f, indent=4, ensure_ascii=False)
                
                logger.info(f"Review file created: {review_file_path}")
                
                # Show what would be uploaded
                total_resources = len(data_files)
                if dcat_files:
                    total_resources += len(dcat_files)
                
                logger.info(f"Dataset would contain {total_resources} resources:")
                for file_path in data_files:
                    logger.info(f"  - {file_path.name} (data)")
                for dcat_file in dcat_files:
                    logger.info(f"  - {dcat_file.name} (DCAT RDF metadata)")
                
                if dcat_metadata:
                    logger.info(f"DCAT metadata: {len(dcat_metadata['datasets'])} datasets found in RDF")
                    for i, ds in enumerate(dcat_metadata['datasets'][:3]):  # Show first 3
                        logger.info(f"  Dataset {i+1}: {ds.get('title', 'Untitled')} ({len(ds.get('distributions', []))} distributions)")
                
                return
        
        # Ensure required fields are present
        dataset_name = dataset_metadata.get('name', sanitize_name(folder_path.name))
        dataset_metadata['name'] = dataset_name
        dataset_metadata['owner_org'] = args.organization
        
        logger.info(f"Processing dataset: {dataset_name}")
        
        # Step 3: Find data files for upload
        data_files = find_data_files(str(folder_path))
        if not data_files:
            logger.error("No data files found to upload.")
            return
        
        logger.info(f"Found {len(data_files)} files to process")
        
        # Step 4: Connect to CKAN
        try:
            ckan = CKANClient(args.ckan_url, CKAN_API_KEY)
            if not ckan.test_connection():
                raise CKANAPIError("Connection test failed")
            logger.info(f"Connected to CKAN at {args.ckan_url}")
        except Exception as e:
            logger.error(f"Failed to connect to CKAN: {e}")
            sys.exit(1)
        
        # Step 5: Create or get dataset with enhanced duplicate detection
        dataset_exists = False
        try:
            ckan_dataset = ckan.get_dataset(dataset_name)
            dataset_exists = True
            logger.info(f"Dataset '{dataset_name}' already exists")
            
        except CKANNotFoundError:
            # Check if a dataset with similar title exists
            if not args.force:
                existing_by_title = ckan.check_dataset_exists_by_title(dataset_metadata.get('title', ''))
                if existing_by_title:
                    logger.warning(f"Found existing dataset with similar title: '{existing_by_title.get('title')}'")
                    logger.warning(f"Existing dataset ID: {existing_by_title.get('name')}")
                    logger.warning("Use --force to proceed with creating a new dataset anyway")
                    if not args.plan:
                        try:
                            response = input("Do you want to update the existing dataset instead? (y/N): ")
                            if response.lower().startswith('y'):
                                dataset_name = existing_by_title.get('name')
                                ckan_dataset = existing_by_title
                                dataset_exists = True
                            else:
                                logger.info("Skipping dataset creation. Use --force to create anyway.")
                                sys.exit(1)
                        except (KeyboardInterrupt, EOFError):
                            logger.info("User cancelled. Use --force to create anyway.")
                            sys.exit(1)
            
            if not dataset_exists:
                logger.info(f"Creating new dataset '{dataset_name}'")
                try:
                    ckan_dataset = ckan.create_dataset(dataset_metadata)
                    logger.info(f"Successfully created dataset with ID: {ckan_dataset['id']}")
                except CKANValidationError as e:
                    logger.error(f"Dataset creation failed - validation error: {e}")
                    sys.exit(1)
        
        # Update existing dataset if force is used
        if dataset_exists and args.force:
            logger.info("Updating dataset metadata (--force used)")
            dataset_metadata['id'] = ckan_dataset['id']
            ckan_dataset = ckan.update_dataset(dataset_metadata)
                
        # Step 6: Upload resources (data files + DCAT files)
        existing_resources = {res['name']: res['id'] for res in ckan_dataset.get('resources', [])}
        
        successful_uploads = 0
        failed_uploads = 0
        
        # Upload data files
        for file_path in data_files:
            logger.info(f"Processing data file: {file_path.name}")
            if upload_resource_to_ckan(ckan, ckan_dataset['id'], file_path, existing_resources):
                successful_uploads += 1
            else:
                failed_uploads += 1
        
        # Upload DCAT RDF files as metadata resources
        if dcat_files:
            for dcat_file in dcat_files:
                logger.info(f"Processing DCAT metadata file: {dcat_file.name}")
                # Create special metadata resource for DCAT files
                try:
                    resource_data = {
                        'name': dcat_file.name,
                        'description': f'DCAT RDF metadata file containing dataset descriptions and distributions',
                        'format': 'RDF',
                        'resource_type': 'metadata'
                    }
                    
                    if dcat_file.name in existing_resources:
                        if args.force:
                            logger.info(f"Updating existing DCAT resource: {dcat_file.name}")
                            resource_data['id'] = existing_resources[dcat_file.name]
                            ckan.update_resource(resource_data, dcat_file)
                            successful_uploads += 1
                        else:
                            logger.info(f"DCAT resource {dcat_file.name} already exists. Use --force to overwrite.")
                            failed_uploads += 1
                    else:
                        logger.info(f"Uploading DCAT metadata resource: {dcat_file.name}")
                        resource_data['package_id'] = ckan_dataset['id']
                        ckan.create_resource(resource_data, dcat_file)
                        successful_uploads += 1
                        
                except Exception as e:
                    logger.error(f"Failed to upload DCAT file {dcat_file.name}: {e}")
                    failed_uploads += 1
        
        # Summary
        logger.info(f"Upload completed: {successful_uploads} successful, {failed_uploads} failed")
        logger.info(f"Dataset URL: {args.ckan_url}/dataset/{dataset_name}")
        
        # Clean up review file after successful upload
        if review_file_path.exists() and successful_uploads > 0:
            try:
                review_file_path.unlink()
                logger.info("Removed review file after successful upload")
            except Exception as e:
                logger.warning(f"Could not remove review file: {e}")
        
    except CKANAPIError as e:
        logger.error(f"CKAN API Error: {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        logger.info("Upload cancelled by user")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        if args.verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()