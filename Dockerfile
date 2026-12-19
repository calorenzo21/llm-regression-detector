# The detector's CLI and its migrations, without any Suite: the Suites, each
# with its Golden dataset, prompts, Variant and Baseline, are mounted at
# /app/suites when the container runs. Nor does the image hold a model or a
# secret: the Variant's and the Judge's providers are reached over the network,
# this machine's Ollama at host.docker.internal, or Anthropic with
# LLM__ANTHROPIC_API_KEY.
#
#   docker build -t regression-detector .
#   mkdir -p reports
#   docker run --rm -e LLM__OLLAMA_HOST=http://host.docker.internal:11434 \
#     -v "$PWD/suites:/app/suites:ro" -v "$PWD/reports:/app/reports" \
#     regression-detector gate email-triage --no-history
#
# On Linux, add --add-host=host.docker.internal:host-gateway. For a Variant or
# a Judge on Anthropic, `-e LLM__ANTHROPIC_API_KEY`, without a value, passes the
# shell's key.
# compose.yaml runs the same image with Postgres for Run history.

# uv and its cache stay in the build stage: the final image copies only /app
FROM ghcr.io/astral-sh/uv:0.11.23 AS uv

FROM python:3.12-slim AS build
COPY --from=uv /uv /bin/uv
WORKDIR /app
# Bytecode is compiled at build time because the runtime user can't write it,
# and uv uses the image's Python rather than downloading one
ENV UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never

# The dependencies first: they change rarely, so a rebuild after a code change
# reuses their cached layer
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Then the package, installed editable as `uv sync` does everywhere: it finds
# migrations/ beside src/. MIT asks that the licence travel with every copy, so
# LICENSE sits at /app and in the package's metadata.
COPY src/ src/
COPY migrations/ migrations/
COPY LICENSE ./
RUN uv sync --frozen --no-dev && .venv/bin/python -m compileall -q src

FROM python:3.12-slim
# uid 1000, the first user on most Linux hosts, so the reports it writes to a
# bind mount belong to that user
RUN useradd --uid 1000 --user-group --no-create-home --home-dir /app detector
WORKDIR /app
# The code stays root's: the detector can run it, not change it
COPY --from=build /app /app
# Where gate writes the reports, and where Run history's default SQLite file goes
RUN mkdir reports results && chown detector:detector reports results
USER detector
ENV PATH="/app/.venv/bin:$PATH"

ENTRYPOINT ["regression-detector"]
CMD ["--help"]
