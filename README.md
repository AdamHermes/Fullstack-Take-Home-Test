# Fieldnotes Sync

Syncs public OptiSigns Help Center articles into Gemini File Search for OptiBot, which uses Gemini 3.5 Flash-Lite.

## Setup and local run

With Python 3.11 or later, run `python -m pip install -r requirements.txt`. Copy `.env.sample` to `.env` and set `GEMINI_API_KEY`. Run `python main.py --create-store` once and save the full `fileSearchStores/...` name as `GEMINI_FILE_SEARCH_STORE`. [Get a Gemini API key](https://aistudio.google.com/apikey)

```sh
python main.py --limit 30
python demo.py
```

Omit `--limit` to sync the full Help Center. Run `python -m unittest discover -s tests` for local tests and `python evaluate_demo.py` for six live answer, citation, and abstention checks against the populated store.

For the one-shot Docker job, substitute your full store name and set `API_KEY` in your shell to the Gemini key. The container runs `main.py` once and exits with code `0` on success.

```sh
docker build -t main.py --build-arg GEMINI_FILE_SEARCH_STORE=fileSearchStores/YOUR_STORE .
docker run --rm -e API_KEY main.py
```

## Daily job

GitHub Actions runs the Docker image daily at 20:17 UTC on a GitHub-hosted Ubuntu runner. Configure `GEMINI_API_KEY` as an Actions secret and `GEMINI_FILE_SEARCH_STORE` as an Actions variable. [Workflow](.github/workflows/daily-sync.yml) · [Upload run, 369 added](https://github.com/AdamHermes/Fullstack-Take-Home-Test/actions/runs/50509703748) · [Scheduled run and `sync-log`, 399 skipped](https://github.com/AdamHermes/Fullstack-Take-Home-Test/actions/runs/50550908832)

The job re-scrapes Zendesk and compares SHA-256 digests in Gemini document metadata. It uploads only new or changed Markdown through the File Search API. Gemini uses whitespace chunking with a 200-token limit and up to 20 tokens of overlap. Logs include `added`, `updated`, `skipped`, indexed files, and estimated chunks.

## Model choice and AI Studio demo

Gemini 3.5 Flash-Lite passed all six live cases. Helium hit this project's Free Tier limit of 20 requests per day (HTTP 429). Hydrogen, 3.8 Flash, and 3.6 Flash failed to complete within the evaluation's 90-second response budget. Direct retries returned HTTP 503 citing high demand.

<a href="screenshot.png"><img src="screenshot.png" width="450" alt="AI Studio preview of OptiBot answering How do I add a YouTube video? with the cited OptiSigns article."></a>
