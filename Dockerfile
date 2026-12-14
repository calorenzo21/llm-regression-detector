# Packages the detector with the Suites (each with its Golden dataset and
# prompts) and the Baseline.
# The LLM stays outside: the container talks to an external Ollama through
# LLM__OLLAMA_HOST (12-factor).
#
#   docker build -t regression-detector .
#   docker run --rm -v "$PWD/results:/app/results" regression-detector db upgrade
#   docker run --rm \
#     -e LLM__OLLAMA_HOST=http://host.docker.internal:11434 \
#     -e LLM__MODEL=qwen2.5:7b \
#     -v "$PWD/results:/app/results" -v "$PWD/reports:/app/reports" \
#     regression-detector run --prompt suites/email-triage/prompts/classifier_v1.yaml

FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1

# The dependencies first: they change rarely, so a rebuild after a code change
# reuses their cached layer
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev

# Then the code and the versioned files
COPY src/ src/
COPY migrations/ migrations/
COPY suites/ suites/
COPY baselines/ baselines/
RUN uv sync --frozen --no-dev

ENTRYPOINT ["uv", "run", "regression-detector"]
CMD ["--help"]
