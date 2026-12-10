# Empaqueta el runner + dataset + prompts + reporting. El LLM NO va dentro:
# el contenedor habla con un Ollama externo vía LLM__OLLAMA_HOST (12-factor).
#
#   docker build -t regression-detector .
#   docker run --rm -v "$PWD/results:/app/results" regression-detector db upgrade
#   docker run --rm \
#     -e LLM__OLLAMA_HOST=http://host.docker.internal:11434 \
#     -e LLM__MODEL=qwen2.5:7b \
#     -v "$PWD/results:/app/results" -v "$PWD/reports:/app/reports" \
#     regression-detector run --prompt prompts/classifier_v1.yaml

FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1

# Capa de dependencias primero: cambia poco, así el rebuild diario solo
# rehace las capas de código (cacheo de capas)
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev

# Ahora el código y los artefactos versionados
COPY src/ src/
COPY migrations/ migrations/
COPY prompts/ prompts/
COPY data/ data/
COPY baselines/ baselines/
RUN uv sync --frozen --no-dev

ENTRYPOINT ["uv", "run", "regression-detector"]
CMD ["--help"]
