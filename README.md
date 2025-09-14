# CKAN Bridge - AI-Powered Dataset Upload Tool

CKAN Bridge is a Python command-line tool that automatically creates and uploads datasets to CKAN (Comprehensive Knowledge Archive Network) instances. It uses AI to generate intelligent narratives and descriptions from local file analysis, supports DCAT RDF metadata import, and provides robust error handling for various file formats.

## Features

- **🤖 AI-Powered Narratives**: Uses Claude AI to generate rich dataset descriptions from file analysis
- **📊 Smart File Analysis**: Extracts column headers from CSV files with advanced encoding detection
- **🗂️ DCAT RDF Support**: Automatically processes DCAT metadata files (.rdf, .ttl, .n3, .jsonld)
- **🔄 Plan Mode**: Generate reviewable metadata files before upload (`--plan`)
- **⚡ Duplicate Detection**: Prevents duplicate uploads, checks existing datasets by name and title
- **💪 Force Mode**: Override existing datasets and resources (`--force`)
- **🛡️ Robust Error Handling**: Continues processing even with problematic files

## Quick Start

### Installation

```bash
pip install -r requirements.txt
```

### Basic Usage

```bash
python ckan-bridge.py -d /path/to/data -c https://your-ckan.org -a your-api-key -o your-org
```

### Environment Variables

```bash
export CKAN_API_KEY="your-ckan-api-key"
export ANTHROPIC_API_KEY="your-claude-api-key"  # Optional for AI narratives
```

## Usage Examples

### Plan Mode (Recommended)
Generate a review file first to inspect metadata before upload:
```bash
python ckan-bridge.py -d ./my-dataset --plan
# Review and edit ckan_metadata_review.json
python ckan-bridge.py -d ./my-dataset
```

### Force Override
Overwrite existing datasets and resources:
```bash
python ckan-bridge.py -d ./my-dataset --force
```

### Skip AI Processing
Use basic descriptions instead of AI-generated narratives:
```bash
python ckan-bridge.py -d ./my-dataset --skip-ai
```

### Verbose Logging
Enable detailed logging for troubleshooting:
```bash
python ckan-bridge.py -d ./my-dataset --verbose
```

## Supported File Types

| Type | Extensions | Analysis |
|------|------------|----------|
| **CSV** | `.csv` | Column headers, encoding detection, error handling |
| **JSON** | `.json` | Structure analysis, array/object detection |
| **GeoJSON** | `.geojson` | Geometry types, properties, CRS information |
| **DCAT RDF** | `.rdf`, `.ttl`, `.n3`, `.jsonld` | Metadata import, dataset creation |
| **Documents** | `.txt`, `.xml`, `.xlsx`, `.pdf` | Basic file information |

## Directory Structure

The tool analyzes directory contents and automatically:
- Uses **folder name** as dataset name
- Uses **file names** as resource names
- Looks for **notes.txt** files for additional context
- **Automatically detects and processes DCAT files**

Example directory:
```
my-dataset/
├── data.csv              # → Resource: "data.csv"
├── locations.geojson     # → Resource: "locations.geojson" 
├── metadata.rdf          # → DCAT metadata import + Resource: "metadata.rdf"
└── notes.txt             # → Incorporated into dataset description
```

## DCAT Integration

CKAN Bridge automatically detects and processes DCAT RDF files:

- **Metadata Import**: Extracts dataset metadata from DCAT RDF
- **Standards Compliant**: Supports DCAT, DCAT-AP, DCAT-US profiles
- **Format Support**: RDF/XML, Turtle, N3, JSON-LD
- **Resource Upload**: Uploads DCAT files as metadata resources in CKAN

## Error Handling

The tool gracefully handles common issues:
- **Encoding Problems**: Detects file encoding and handles bad characters
- **Malformed Files**: Continues processing other files if one fails
- **Network Issues**: Provides clear error messages and retry suggestions
- **Duplicate Detection**: Prevents accidental overwrites without `--force`

## Command Line Options

```
-d, --directory      Directory containing data files (required)
-c, --ckan-url       CKAN instance URL (required)
-a, --api-key        CKAN API key (or set CKAN_API_KEY env var)
-o, --organization   CKAN organization ID or name (required)
--force              Overwrite existing datasets and resources
--plan               Generate review file without uploading
--skip-ai            Skip AI narrative generation
--verbose, -v        Enable verbose logging
```

## Requirements

- Python 3.8+
- Valid CKAN instance with API access
- Optional: Anthropic API key for AI narratives

## Dependencies

- `requests>=2.31.0` - HTTP client for CKAN API
- `anthropic>=0.20.0` - Claude AI integration
- `pandas>=2.0.0` - CSV file analysis  
- `chardet>=5.2.0` - Encoding detection
- `rdflib>=7.0.0` - DCAT RDF parsing

## License

Open source project for CKAN data management automation.