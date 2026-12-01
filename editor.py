"""Launch the web editor for the paper database.

    python editor.py

Opens http://localhost:8000 in your browser. Saving writes one YAML file per
changed paper under data/papers/ and rebuilds the site preview in _site/.
"""
from src.web_editor_server import start_server


def main():
    start_server()


if __name__ == '__main__':
    main()
