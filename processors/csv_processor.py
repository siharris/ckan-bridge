import pandas as pd
import logging
import chardet
import csv
from typing import Dict, Any, List, Optional
from .base_processor import BaseProcessor


class CSVProcessor(BaseProcessor):
    """Processor for CSV files."""
    
    def _detect_encoding(self) -> str:
        """Detect file encoding using chardet."""
        try:
            with open(self.file_path, 'rb') as f:
                raw_data = f.read(10000)  # Read first 10KB for detection
            
            result = chardet.detect(raw_data)
            encoding = result.get('encoding', 'utf-8')
            confidence = result.get('confidence', 0)
            
            logging.info(f"Detected encoding for {self.file_name}: {encoding} (confidence: {confidence:.2f})")
            
            # If confidence is low, try common encodings
            if confidence < 0.7:
                for fallback_encoding in ['utf-8', 'latin1', 'cp1252', 'iso-8859-1']:
                    try:
                        with open(self.file_path, 'r', encoding=fallback_encoding) as f:
                            f.read(1000)  # Try to read a bit
                        logging.info(f"Using fallback encoding: {fallback_encoding}")
                        return fallback_encoding
                    except UnicodeDecodeError:
                        continue
            
            return encoding or 'utf-8'
            
        except Exception as e:
            logging.warning(f"Encoding detection failed for {self.file_name}: {e}, using utf-8")
            return 'utf-8'
    
    def _read_csv_with_error_handling(self, encoding: str, nrows: Optional[int] = None) -> pd.DataFrame:
        """Read CSV with detailed error reporting for encoding issues."""
        try:
            return pd.read_csv(self.file_path, encoding=encoding, nrows=nrows, on_bad_lines='skip')
        
        except UnicodeDecodeError as e:
            # Show detailed error information
            logging.error(f"Unicode decode error in {self.file_name}: {e}")
            
            # Try to show the problematic line
            try:
                with open(self.file_path, 'rb') as f:
                    lines = f.readlines()
                
                # Find the line containing the error
                byte_pos = e.start if hasattr(e, 'start') else 0
                current_pos = 0
                problem_line_num = 0
                problem_line = b""
                
                for i, line in enumerate(lines):
                    if current_pos <= byte_pos < current_pos + len(line):
                        problem_line_num = i + 1
                        problem_line = line
                        break
                    current_pos += len(line)
                
                if problem_line:
                    logging.error(f"Problem in line {problem_line_num}:")
                    logging.error(f"Raw bytes: {problem_line[:100]}...")
                    
                    # Try to show readable part
                    try:
                        readable_part = problem_line.decode(encoding, errors='replace')
                        logging.error(f"Readable part: {readable_part[:100]}...")
                    except:
                        logging.error("Could not decode any part of the line")
                        
                    # Show the specific problematic byte
                    if hasattr(e, 'start'):
                        rel_pos = byte_pos - current_pos + len(line) - len(problem_line)
                        if 0 <= rel_pos < len(problem_line):
                            bad_byte = problem_line[rel_pos]
                            logging.error(f"Problematic byte at position {rel_pos}: 0x{bad_byte:02x} ('{chr(bad_byte) if 32 <= bad_byte <= 126 else '?'}')")
            
            except Exception as debug_error:
                logging.error(f"Could not debug encoding error: {debug_error}")
            
            # Try with error handling
            try:
                logging.info(f"Attempting to read {self.file_name} with error replacement...")
                return pd.read_csv(self.file_path, encoding=encoding, errors='replace', nrows=nrows, on_bad_lines='skip')
            except Exception as fallback_error:
                logging.error(f"Even error replacement failed: {fallback_error}")
                raise
        
        except Exception as e:
            logging.error(f"Unexpected error reading CSV {self.file_name}: {e}")
            raise

    def analyze_content(self) -> Dict[str, Any]:
        """Analyze CSV file and return metadata with robust encoding handling."""
        encoding_used = None
        
        try:
            # Detect encoding
            encoding_used = self._detect_encoding()
            
            # Read just the first few rows to analyze structure
            df = self._read_csv_with_error_handling(encoding_used, nrows=100)
            
            analysis = {
                'encoding': encoding_used,
                'columns': list(df.columns),
                'column_count': len(df.columns),
                'row_count_sample': len(df),
                'data_types': {col: str(dtype) for col, dtype in df.dtypes.items()},
                'has_missing_values': df.isnull().any().any(),
                'numeric_columns': list(df.select_dtypes(include=['number']).columns),
                'text_columns': list(df.select_dtypes(include=['object']).columns),
                'sample_data': df.head(3).to_dict('records')
            }
            
            # Try to get full row count
            try:
                full_df = self._read_csv_with_error_handling(encoding_used)
                analysis['total_rows'] = len(full_df)
            except Exception as count_error:
                logging.warning(f"Could not get full row count for {self.file_name}: {count_error}")
                analysis['total_rows'] = analysis['row_count_sample']
                analysis['row_count_warning'] = str(count_error)
                
            return analysis
            
        except Exception as e:
            error_msg = str(e)
            logging.error(f"Error analyzing CSV {self.file_path}: {error_msg}")
            
            # Return partial analysis with error info
            return {
                'columns': [],
                'column_count': 0,
                'row_count_sample': 0,
                'encoding_attempted': encoding_used,
                'error': error_msg,
                'error_type': type(e).__name__,
                'analysis_failed': True
            }
    
    def get_resource_description(self) -> str:
        """Generate description for CSV resource."""
        analysis = self.analyze_content()
        
        if analysis.get('analysis_failed'):
            error_info = f" (Error: {analysis.get('error_type', 'Unknown')}"
            if analysis.get('encoding_attempted'):
                error_info += f", tried encoding: {analysis['encoding_attempted']}"
            error_info += ")"
            return f"CSV file: {self.file_name}{error_info}"
        
        description_parts = [
            f"CSV dataset containing {analysis.get('total_rows', 'unknown')} rows",
            f"and {analysis['column_count']} columns"
        ]
        
        # Add encoding info if detected
        if analysis.get('encoding') and analysis['encoding'] != 'utf-8':
            description_parts.append(f"encoding: {analysis['encoding']}")
        
        if analysis['columns']:
            if len(analysis['columns']) <= 5:
                description_parts.append(f"Columns: {', '.join(analysis['columns'])}")
            else:
                description_parts.append(f"Key columns include: {', '.join(analysis['columns'][:5])}")
        
        if analysis['numeric_columns']:
            description_parts.append(f"Contains numeric data for: {', '.join(analysis['numeric_columns'][:3])}")
        
        # Add warning if there were issues
        if analysis.get('row_count_warning'):
            description_parts.append("(partial analysis due to encoding issues)")
            
        return ". ".join(description_parts) + "."