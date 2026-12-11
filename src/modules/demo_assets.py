"""Report template and figure metadata shared by the demo pipelines."""

import json
import os

from jinja2 import Template


with open("assets/template.md", encoding="utf-8") as f:
    tmpl = Template(f.read())

def load_figures():
    available_figures = read_figures("in/fig", "in/fig/figures_metadata.json")
    paths = [meta["path_to_fig"] for meta in available_figures.values()]
    descriptions = [meta["description"] for meta in available_figures.values()]
            
    return available_figures, paths, descriptions

def read_figures(directory, metadata_file):
    
    # Load metadata from JSON file
    with open(metadata_file, 'r', encoding="utf-8") as f:
        metadata = json.load(f)
    
    # List all figures in directory
    image_extensions = ('.png', '.jpg')
    F = [figure for figure in os.listdir(directory) 
         if figure.lower().endswith(image_extensions)]
    
    # Create dictionary D combining directory listing with metadata
    D = {}
    for figure in F:
        D[figure] = {
            "path_to_fig": os.path.join(directory, figure).replace("\\", "/"),
            "description": metadata.get(figure, {}).get("description", ""),
        }
    
    return D

def format_figures_for_prompt(available_figures: dict) -> tuple:
    """Return (paths_str, snippets_str) for the prompt.

    paths_str: one bare path per line (kept for reference).
    snippets_str: one ready-to-paste markdown image embed per line, in the form
        ![description](path). The LLM places a figure by copying a whole snippet
        verbatim, which it does reliably; assembling the syntax from separate
        path/description lists, it does not.
    """
    paths_lines = []
    snippet_lines = []
    for filename, meta in available_figures.items():
        path = meta["path_to_fig"]
        # `]` in the alt text would break the ![...]() syntax; newlines too.
        alt = (meta.get("description") or "").replace("]", ")").replace("\n", " ").strip()
        paths_lines.append(f"- {path}")
        snippet_lines.append(f"![{alt}]({path})")
    return "\n".join(paths_lines), "\n".join(snippet_lines)
