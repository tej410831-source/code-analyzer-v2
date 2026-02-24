"""
File Scanner
Recursively discovers code files.
"""

import os
from pathlib import Path
from typing import List

class FileScanner:
    def __init__(self, root_path: Path):
        self.root_path = root_path
        self.extensions = {'.py', '.c', '.cpp', '.cc', '.h', '.hpp', '.java'}
        self.ignore_dirs = {
            '.git', 'node_modules', '__pycache__', 'venv', '.venv',
            'build', 'dist', '.tox', '.mypy_cache', '.pytest_cache',
            'target', 'bin', 'obj'
        }
    
    def scan(self) -> List[Path]:
        """Scan for code files."""
        if self.root_path.is_file():
            if self.root_path.suffix in self.extensions:
                return [self.root_path]
            return []
            
        code_files = []
        
        for root, dirs, files in os.walk(self.root_path):
            # Skip common ignored directories
            dirs[:] = [d for d in dirs if d not in self.ignore_dirs]
            
            for file in files:
                file_path = Path(root) / file
                if file_path.suffix in self.extensions:
                    code_files.append(file_path)
        
        return code_files
