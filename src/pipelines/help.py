from pathlib import Path

from fastapi.responses import FileResponse
from nicegui import app

PROJECT_ROOT = Path(__file__).resolve().parents[2]

app.add_static_file(
    url_path='/assets/media/mar_ai_logo.png',
    local_file=PROJECT_ROOT / 'assets/media/mar_ai_logo.png',
)


@app.get('/help', include_in_schema=False)
def help_screen() -> FileResponse:
    return FileResponse(PROJECT_ROOT / 'docs/marai-wiki.html')
