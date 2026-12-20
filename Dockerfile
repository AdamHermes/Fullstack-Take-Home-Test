FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && mkdir /app/articles \
    && chown 10001:10001 /app/articles

COPY main.py zendesk_source.py vector_store.py ./
USER 10001:10001
ARG GEMINI_FILE_SEARCH_STORE
ENV GEMINI_FILE_SEARCH_STORE=${GEMINI_FILE_SEARCH_STORE}
ENTRYPOINT ["python", "main.py"]
