import arxiv
from typing import Dict, Any, Optional, Tuple
import re

class YAMLUpdater:
    def __init__(self):
        self.client = arxiv.Client()
        self.failed_papers = []
        
    def extract_year_from_id(self, paper_id: str) -> Optional[int]:
        """Extract year from paper ID (e.g., 'smith2024gaussian' -> 2024)."""
        match = re.search(r'20\d{2}', paper_id)
        if match:
            return int(match.group(0))
        return None
        
    def extract_arxiv_id(self, url: str) -> Optional[str]:
        """Extract arXiv ID from paper URL."""
        if not url:
            return None
            
        if 'arxiv.org' in url:
            match = re.search(r'(\d{4}\.\d{4,5}(?:v\d+)?)', url)
            if match:
                return match.group(1)
        return None

    def get_fallback_date(self, entry: Dict[str, Any]) -> Optional[str]:
        """Create a fallback date from paper ID or year field."""
        # Try to get year from paper ID
        paper_id = entry.get('id', '')
        year = self.extract_year_from_id(paper_id)
        
        # If not found in ID, try year field
        if not year and 'year' in entry:
            try:
                year = int(entry['year'])
            except (ValueError, TypeError):
                pass
        
        if year:
            # Use middle of the year as approximate date
            return f"{year}-07-01T00:00:00"
            
        return None

    def process_paper(self, entry: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        """Process a single paper entry."""
        paper_id = entry.get('id', 'unknown')
        
        # Skip if already has date
        if 'publication_date' in entry:
            return entry, True
            
        paper_url = entry.get('paper', '')
        print(f"Processing {paper_id} - URL: {paper_url}")
        
        try:
            arxiv_id = self.extract_arxiv_id(paper_url)
            if arxiv_id:
                # Try to get date from arXiv
                search = arxiv.Search(id_list=[arxiv_id])
                results = list(self.client.results(search))
                
                if results:
                    entry['publication_date'] = results[0].published.isoformat()
                    entry['date_source'] = 'arxiv'
                    print(f"Updated {paper_id} with arXiv date {entry['publication_date']}")
                    return entry, True
            
            # If we couldn't get arXiv date, try fallback
            fallback_date = self.get_fallback_date(entry)
            if fallback_date:
                entry['publication_date'] = fallback_date
                entry['date_source'] = 'estimated'
                print(f"Updated {paper_id} with estimated date {fallback_date}")
                return entry, True
                
            self.failed_papers.append((paper_id, "No date source available"))
            return entry, False
            
        except Exception as e:
            self.failed_papers.append((paper_id, str(e)))
            return entry, False
