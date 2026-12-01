import re
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import arxiv

try:  # imported as src.arxiv_integration by the editor, as a script by tools
    from src.database import derive_id
except ImportError:  # pragma: no cover
    from database import derive_id


class ArxivIntegration:
    def __init__(self):
        self.client = arxiv.Client()

    def extract_arxiv_id(self, url_or_id: str) -> str:
        """Extract arXiv ID from URL or return the ID if already in correct format."""
        url_or_id = url_or_id.strip()
        if not url_or_id.startswith('http'):
            url_or_id = 'https://' + url_or_id
        parsed = urlparse(url_or_id)
        path = parsed.path
        if 'abs' in path or 'pdf' in path:
            arxiv_id = path.split('/')[-1]
            if arxiv_id.endswith('.pdf'):
                arxiv_id = arxiv_id[:-4]
        else:
            arxiv_id = path.strip('/')
        if not re.match(r'^\d{4}\.\d{4,5}(?:v\d+)?$', arxiv_id):
            raise ValueError("Invalid arXiv ID format")
        return arxiv_id

    def get_paper(self, url_or_id: str) -> Optional[Dict[str, Any]]:
        """Fetch paper details from arXiv using its ID or URL."""
        try:
            arxiv_id = self.extract_arxiv_id(url_or_id)
            search = arxiv.Search(id_list=[arxiv_id], max_results=1)
            results = list(self.client.results(search))
            if not results:
                return None
            paper = results[0]
            entry = {
                "title": paper.title,
                "authors": ', '.join(author.name for author in paper.authors),
                "year": str(paper.published.year),
                "abstract": paper.summary,
                "project_page": None,
                "paper": f"https://arxiv.org/pdf/{arxiv_id}.pdf",
                # The bare identifier, without a version suffix: it is what
                # duplicate detection compares.
                "arxiv_id": re.sub(r'v\d+$', '', arxiv_id),
                "code": None,
                "video": None,
                "tags": [],
            }
            # Same rule as every other entry (ASCII surname + year + first
            # title word), so 'Müller' gives 'muller2022instant'.
            paper_id = derive_id(entry) or f"arxiv{arxiv_id.replace('.', '')}"
            entry = {"id": paper_id, **entry,
                     "thumbnail": f"assets/thumbnails/{paper_id}.jpg"}
            return entry
        except Exception as e:
            print(f"Error fetching from arXiv: {str(e)}")
            return None
