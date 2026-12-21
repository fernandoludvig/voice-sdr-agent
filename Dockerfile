# Worker image for LiveKit Cloud (`lk agent create` / `lk agent deploy` build it remotely).
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
RUN useradd --create-home --uid 10001 app
WORKDIR /app

# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY company.yaml ./
COPY src ./src
RUN uv sync --locked --no-dev && chown -R app:app /app

USER app
# Silero VAD weights, baked into the image so a cold start doesn't download them.
RUN uv run --no-sync python -m sdr.voice download-files

CMD ["uv", "run", "--no-sync", "python", "-m", "sdr.voice", "start"]
