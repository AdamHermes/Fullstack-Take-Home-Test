# Fieldnotes Sync

Indexes public OptiSigns Help Center articles for a support assistant. A daily run fetches the English Help Center again and sends only new or changed Markdown to Gemini File Search.

## Run locally

Use Python 3.11 or later. Install with `python -m pip install -r requirements.txt`. Try the 30-article sample, which includes the YouTube guide:

```sh
python main.py --scrape-only --limit 30
```

Copy `.env.sample` to `.env` and set `GEMINI_API_KEY` from [Google AI Studio](https://aistudio.google.com/apikey). Run `python main.py --create-store` once. Save the complete `fileSearchStores/...` name as `GEMINI_FILE_SEARCH_STORE`. Use a dedicated store in the same Google Cloud project as the key.

```sh
python main.py --limit 30   # Index a sample through the API
python demo.py             # Ask the YouTube question with Gemini File Search
docker build -t fieldnotes-sync .
docker run --rm --env-file .env fieldnotes-sync  # Sync the full Help Center once
```

Each Markdown file keeps its article ID and source URL. Gemini document metadata tracks the Zendesk ID and SHA-256 digest. A replacement is indexed before its prior version is removed. Logs include `added`, `updated`, `skipped`, and completed file counts. File Search uses whitespace chunks of up to 200 tokens with up to 20 tokens of overlap. The log estimates the chunk count from Markdown because the API does not return the exact count.

Run the offline tests with `python -m unittest discover -s tests -v`.

## Daily job and AI Studio demo

On GitHub, set `GEMINI_API_KEY` as an Actions secret and `GEMINI_FILE_SEARCH_STORE` as an Actions variable. Run **Daily sync** manually on the default branch. The [workflow](.github/workflows/daily-sync.yml) also runs daily at 20:17 UTC. See the [successful run and `sync-log` artifact](https://github.com/AdamHermes/Fullstack-Take-Home-Test/actions/runs/50509703748).

For the screenshot, use [AI Studio Build](https://aistudio.google.com/apps) with a server-side Gemini call to the existing store. Set the matching project's `GEMINI_API_KEY` as an app secret. Configure `gemini-3.5-flash-lite`, the [system prompt](system-prompt.txt), and the File Search tool with `file_search_store_names` set to the store name. Ask **“How do I add a YouTube video?”** and capture the answer with its article URL. See the [Gemini File Search guide](https://aistudio.google.com/docs/file-search).
