# Fieldnotes Sync

Indexes public OptiSigns Help Center articles for a support assistant. A daily run fetches the English Help Center again and sends only new or changed Markdown to OpenAI.

## Run locally

Use Python 3.11 or later. Install with `python -m pip install -r requirements.txt`. Try the 30-article sample, which includes the YouTube guide:

```sh
python main.py --scrape-only --limit 30
```

Copy `.env.sample` to `.env` and set `API_KEY` from an OpenAI API project with model access and billing. Run `python main.py --create-store` once and save the ID as `OPENAI_VECTOR_STORE_ID`. Use this dedicated store for the project.

```sh
python main.py --limit 30   # Index a sample through the API
python demo.py             # Ask the YouTube question with File Search
docker build -t fieldnotes-sync .
docker run --rm --env-file .env fieldnotes-sync  # Sync the full Help Center once
```

Each Markdown file keeps its article ID and source URL. The vector store tracks the Zendesk ID and SHA-256 digest. A replacement is indexed before its prior version is detached. Logs include `added`, `updated`, `skipped`, and completed file counts. OpenAI uses 800-token chunks with a 400-token overlap. The chunk total is estimated from the Markdown because the API does not report exact embedding counts.

Run the offline tests with `python -m unittest discover -s tests -v`.

## Daily job and Playground demo

On GitHub, set `API_KEY` as an Actions secret and `OPENAI_VECTOR_STORE_ID` as an Actions variable. Run **Daily sync** once manually on the default branch. The [workflow](.github/workflows/daily-sync.yml) then runs daily at 20:17 UTC and saves a `sync-log` artifact. Add the successful run URL here for submission.

In [OpenAI Playground](https://platform.openai.com/playground/chat), paste the [system prompt](system-prompt.txt) and attach the indexed vector store through File Search. Ask **“How do I add a YouTube video?”** and add the screenshot showing the answer and article URL here. This uses [Responses and File Search](https://developers.openai.com/api/docs/guides/tools-file-search), which replaced the retired Assistants API.
