<p align="center">
  <img src="assets/media/mar_ai_logo.png" alt="MAR(AI) logo" width="128">
</p>

# MAR(AI) Maritime Investigation Demo

MAR(AI) is a research demonstrator for exploring maritime incident evidence. It includes an Ollama-backed chatbot, an in-app guide, and a workflow that generates an investigation report from saved vessel replay logs and indexed evidence for the Scot Carrier and Karin Høj case.

## Quick start

Install Docker Engine with Docker Compose v2, or Docker Desktop. Open a terminal in the extracted `marai-demo` folder and run:

```sh
docker compose up --build -d
```

The first run downloads the Docker images and about 10 GB of model weights. Follow model setup from a second terminal:

```sh
docker compose logs -f models
```

When the app has started, open [MAR(AI) on localhost](http://127.0.0.1:8080). Stop it with `docker compose down`. Downloaded models persist in the Compose volume and reports remain in `out/`.

## Walkthrough

1. Open **Chat** and ask “What are the steps in a marine safety investigation?”
2. Enable **Use database** and ask “What evidence describes the final approach of Scot Carrier and Karin Høj?” Expand **Retrieved passages** to inspect the evidence.
3. Open **About** for the operator guide and technical reference.
4. Open **Run Investigation**. The report page shows progress as the sections are drafted and assembled. Select **Download PDF** when it finishes. The Markdown and PDF are also written to `out/`.

## Docker services

| Service | Role |
| --- | --- |
| `ollama` | Serves models on the private Compose network. A health check confirms the server is ready. The `ollama-models` volume stores model weights. |
| `models` | Runs once Ollama is healthy. It loads the model inventory and pulls any missing model, then exits. |
| `app` | Builds the NiceGUI application and waits for model setup. It connects to `http://ollama:11434` through `OLLAMA_HOST`, binds the UI to local port 8080, and writes reports to the host-mounted `out/` directory. |

The Python dependencies are pinned in `requirements.txt`. The app image includes the logo, required figures, help page, report templates, curated Chroma index, and saved replay data.

## Models

| Ollama model | Purpose | Download |
| --- | --- | --- |
| [`llama3.1:8b`](https://ollama.com/library/llama3.1:8b) | Chat replies and investigation report drafting | 4.9 GB |
| [`qwen3-embedding`](https://ollama.com/library/qwen3-embedding:latest) | Query embeddings for the bundled 4,096-dimensional Chroma index | 4.7 GB |

### Apple Silicon

Use native Ollama for GPU acceleration. Start Ollama and Docker Desktop, then run:

```sh
ollama pull llama3.1:8b
ollama pull qwen3-embedding
OLLAMA_HOST=http://host.docker.internal:11434 docker compose up --build -d --no-deps app
```

## Development

- The application entry point is `main.py`. The three pages are under `src/pipelines/`.
- The demo modules under `src/modules/` handle assets, evidence retrieval, and the report section graph. The in-app guide is `docs/marai-wiki.html`.
- Edit `assets/prompt_templates.json` for section prompts and `assets/template.md` for the report layout.
- Saved input logs and the video are under `replay/`. Indexed passages are under `assets/conf/`, with figure files and metadata under `in/fig/`. Keep the embedding model and index compatible when updating the evidence.
- After changing the source, run `docker compose up --build -d` again, using the native command above if applicable. To update dependencies, edit `requirements.in` and run `uv pip compile --universal --python-version 3.12.12 requirements.in -o requirements.txt`.

The application and its generated reports are intended for research demonstration. Check material findings against the underlying evidence.
