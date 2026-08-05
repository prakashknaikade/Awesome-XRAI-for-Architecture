import yaml
import sys
import os
import re
from pathlib import Path
import requests
import time
from urllib3.util.retry import Retry
from requests.adapters import HTTPAdapter
from github import Github

# Configure requests for better reliability
session = requests.Session()
retries = Retry(
    total=3,
    backoff_factor=1,
    status_forcelist=[408, 429, 500, 502, 503, 504],
    allowed_methods=["HEAD", "GET"]
)
adapter = HTTPAdapter(max_retries=retries)
session.mount('http://', adapter)
session.mount('https://', adapter)

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8'
}

YAML_PATH = "awesome_xrai_architecture_papers.yaml"


def load_allowed_tags(path=YAML_PATH):
    """The vocabulary a paper may be tagged with.

    src/taxonomy.py is the source of truth, so a tag can be introduced there
    before any paper uses it. Tags already present in the database are also
    accepted, so an existing entry never becomes retroactively invalid.

    (The original hardcoded list was inherited from the upstream Gaussian
    Splatting project -- "2DGS", "Event Camera" -- and shared almost nothing
    with this taxonomy, so it rejected essentially every entry.)
    """
    tags = set()
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from taxonomy import ALL_TAGS
        tags |= set(ALL_TAGS)
    except Exception as exc:
        print(f"Warning: could not load taxonomy ({exc}); falling back to corpus tags")

    with open(path, 'r', encoding='utf-8') as f:
        entries = yaml.safe_load(f) or []
    for entry in entries:
        for tag in entry.get('tags') or []:
            tags.add(str(tag).strip())
    return tags

def validate_url(url, required=False):
    """Validate URL with fallback to GET if HEAD fails"""
    if not url:
        return None if not required else "URL is missing or empty"
        
    try:
        # First try HEAD request
        response = session.head(url, headers=headers, timeout=30, allow_redirects=True)
        
        # If HEAD fails, try GET
        if response.status_code in [405, 400, 403]:
            response = session.get(url, headers=headers, timeout=30, allow_redirects=True, stream=True)
            response.close()
        
        valid_codes = {200, 301, 302, 303, 307, 308}
        if response.status_code not in valid_codes:
            return f"URL returns {response.status_code}"
            
        return None
            
    except requests.Timeout:
        return "URL timed out"
    except requests.RequestException as e:
        return f"Error accessing URL: {str(e)}"
    except Exception as e:
        return f"Unexpected error: {str(e)}"

def get_changed_entries():
    """Get entries that were changed or added in this PR"""
    # Initialize GitHub client
    g = Github(os.getenv('GITHUB_TOKEN'))
    repo = g.get_repo(os.getenv('REPO'))
    pr = repo.get_pull(int(os.getenv('PR_NUMBER')))
    
    # Load both versions of the YAML file
    with open("awesome_xrai_architecture_papers.yaml", 'r') as file:
        new_yaml = yaml.safe_load(file)
    
    try:
        # Get base content
        base_content = repo.get_contents("awesome_xrai_architecture_papers.yaml", ref=pr.base.sha).decoded_content.decode()
        base_yaml = yaml.safe_load(base_content)
    except:
        # If file doesn't exist in base, all entries are new
        base_yaml = []
    
    # Create dictionary of existing entries by ID
    base_entries = {entry['id']: entry for entry in base_yaml} if base_yaml else {}
    
    # Find changed or new entries
    changed_entries = []
    for entry in new_yaml:
        entry_id = entry['id']
        if entry_id not in base_entries:
            print(f"New entry found: {entry_id}")
            changed_entries.append(entry)
        elif entry != base_entries[entry_id]:
            print(f"Modified entry found: {entry_id}")
            changed_entries.append(entry)
    
    return changed_entries

def validate_structure(entries, all_entries):
    """Offline checks: required fields, tag vocabulary, BibTeX presence.

    Split out from the URL checks so CI can gate a deploy on these without
    making a network request per paper.
    """
    errors = []
    allowed_tags = load_allowed_tags()
    seen_ids = {}
    for idx, entry in enumerate(all_entries):
        seen_ids.setdefault(entry.get('id'), []).append(idx + 1)

    for entry in entries:
        pid = entry.get('id')
        if not pid:
            errors.append("Entry missing ID")
            continue

        if len(seen_ids.get(pid, [])) > 1:
            errors.append(f"Entry {pid}: duplicate id (entries {seen_ids[pid]})")

        for field in ('title', 'authors', 'year', 'primary_category'):
            if not str(entry.get(field) or '').strip():
                errors.append(f"Entry {pid}: missing required field '{field}'")

        # Tags
        tags = entry.get('tags', [])
        if not tags:
            errors.append(f"Entry {pid}: No tags provided")
        else:
            unknown = [t for t in tags if not str(t).startswith('Year ') and t not in allowed_tags]
            if unknown:
                errors.append(
                    f"Entry {pid}: tags not used anywhere else in the database: {unknown}. "
                    f"Reuse an existing tag, or add it deliberately if the taxonomy should grow."
                )
            if not [t for t in tags if not str(t).startswith('Year ')]:
                errors.append(f"Entry {pid}: Must have at least one non-Year tag")

        # BibTeX
        bibtex = str(entry.get('bibtex') or '').strip()
        if not bibtex:
            errors.append(
                f"Entry {pid}: no bibtex entry. Run: python src/bibtex_sync.py"
            )
        else:
            m = re.match(r'@(\w+)\s*\{\s*([^,]+),', bibtex)
            if not m:
                errors.append(f"Entry {pid}: bibtex is not a well-formed entry")
            elif m.group(2).strip() != pid:
                errors.append(
                    f"Entry {pid}: bibtex citation key is '{m.group(2).strip()}', expected '{pid}'. "
                    f"Run: python src/bibtex_sync.py --refresh"
                )
            elif bibtex.count('{') != bibtex.count('}'):
                errors.append(f"Entry {pid}: bibtex has unbalanced braces")

    return errors


def validate_entries(entries):
    """Validate the specified entries (structure + reachable URLs)."""
    url_fields = {
        'paper': True,
        'project_page': False,
        'code': False,
        'video': False
    }

    with open(YAML_PATH, 'r', encoding='utf-8') as file:
        all_entries = yaml.safe_load(file)

    errors = validate_structure(entries, all_entries)

    entry_indices = {entry['id']: idx + 1 for idx, entry in enumerate(all_entries)}

    for entry in entries:
        if not entry.get('id'):
            continue
        print(f"\nValidating entry #{entry_indices.get(entry['id'], '?')}: {entry['id']}")

        # URL validation
        for field, required in url_fields.items():
            value = entry.get(field)
            if value or required:
                print(f"Checking {field} URL: {value}")
                error = validate_url(value, required)
                if error:
                    errors.append(f"Entry {entry['id']}: {field} {error}")
                # Add delay between requests
                time.sleep(1)

    return errors

def main():
    # --structure-only runs the offline checks over the whole database. The
    # deploy workflow uses it as a gate; it needs no GitHub token and makes no
    # network requests.
    if '--structure-only' in sys.argv:
        with open(YAML_PATH, 'r', encoding='utf-8') as file:
            all_entries = yaml.safe_load(file) or []
        errors = validate_structure(all_entries, all_entries)
        if errors:
            print(f"\n❌ {len(errors)} validation error(s):")
            for error in errors:
                print(f"  {error}")
            sys.exit(1)
        print(f"✅ {len(all_entries)} entries passed structural validation")
        sys.exit(0)

    try:
        changed_entries = get_changed_entries()
        if not changed_entries:
            print("No entries were changed in this PR")
            sys.exit(0)

        print(f"\nFound {len(changed_entries)} changed/new entries to validate")
        errors = validate_entries(changed_entries)

        if errors:
            print("\n❌ Validation errors found:")
            for error in errors:
                print(error)
            sys.exit(1)
        else:
            print("\n✅ All changed entries passed validation!")

    except Exception as e:
        print(f"\n❌ Error during validation: {str(e)}")
        sys.exit(1)

if __name__ == "__main__":
    main()
