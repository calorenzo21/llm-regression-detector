# Model Regression Detection System

Pipeline estilo CI/CD que evalúa un feature LLM (clasificador de emails de soporte)
contra un golden dataset verificado a mano en cada cambio de prompt o modelo,
compara caso a caso contra el run anterior, y bloquea el merge cuando detecta una
regresión crítica — incluso cuando el accuracy global *mejora*.

**El hallazgo que define el diseño:** en nuestro demo, una "optimización" del prompt
subió el accuracy global +2.5 pts… mientras hundía la categoría `general` 40 puntos
y rompía 2 casos que funcionaban. Un gate que solo mira el número global habría
aprobado ese deploy. Este no.

```
suites/*/prompts ┐
                 ├─> runner ──>   Run   ──> SQLite ──┐
suites/*/*.jsonl ┘   (40 casos, temp=0)              ├─> diff ──> status ──> reporte HTML
                                                     │            (ok/warn/critical)  + Slack
                                    run anterior ────┘            + exit code (gate de CI)
```

## Quickstart

Requisitos: [uv](https://docs.astral.sh/uv/) y [Ollama](https://ollama.com) con un modelo descargado (`ollama pull qwen2.5:7b`).

```bash
make setup                                                     # dependencias en Python 3.12 + git hooks
make help                                                      # lint, format, typecheck, test
make test                                                      # unit, integración y CLI end-to-end, con cobertura (falla bajo 85%)
uv run regression-detector db upgrade                          # crea o migra el historial de runs
uv run regression-detector run --prompt suites/email-triage/prompts/classifier_v1.yaml --judge
uv run regression-detector gate email-triage                  # gate de la Suite contra su Baseline
uv run regression-detector history                             # runs guardados
```

Comandos: `gate` · `run` · `history` · `drift` · `export-baseline` · `compare-baseline` (gate de CI) · `db upgrade`.
Todos aceptan `--format json`, que deja en stdout solo el JSON del resultado, y `--verbose`,
que sube el nivel del log de diagnóstico, siempre en stderr.

El historial de runs vive en SQLite por defecto (`results/eval.db`); con
`DB__URL=postgresql+psycopg://usuario:clave@host:5432/base` pasa a Postgres sin tocar
código. `run`, `history`, `drift` y `export-baseline` se niegan a usar una base sin
migrar y nombran `db upgrade`. Los tests de Postgres levantan un contenedor con
testcontainers: sin Docker se saltan en local (en CI siempre corren). Con Colima,
exporta `TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE=/var/run/docker.sock`.
Códigos de salida de `gate`: `0` ok/warning · `1` crítico (bloquea merge) · `2` error de uso · `3` Promotion
requerida · `4` error de infraestructura. `run` y `compare-baseline`: `0` ok/warning · `2` crítico.

## Cómo añadir casos al golden dataset

1. Añade una línea a `suites/email-triage/golden_dataset.jsonl` (un JSON por línea, campos de `DatasetCase`).
2. Las **etiquetas las decide un humano** — los emails pueden redactarse con LLM, pero
   la categoría esperada es una decisión de política del producto (los casos límite
   no tienen respuesta "objetiva": tienen la respuesta que TU routing necesita).
3. El `expected_difficulty` estratifica el reporte; `notes` documenta por qué el caso existe.
4. El dataset se versiona por **hash de contenido** automáticamente. Tras cambiarlo, el
   primer run se convierte en el nuevo baseline (no se puede diffear contra otro examen)
   y hay que re-exportar `baselines/baseline.json` para CI.

## Cómo ajustar los umbrales

Variables de entorno (ver `.env.example`):

| Variable | Default | Significado |
|---|---|---|
| `WARNING_THRESHOLD` | 0.03 | caída global que marca WARNING |
| `CRITICAL_THRESHOLD` | 0.08 | caída global que marca CRITICAL |
| `CATEGORY_CRITICAL_THRESHOLD` | 0.25 | caída de UNA categoría que es CRITICAL aunque el global suba |
| `DRIFT_WINDOW` / `DRIFT_THRESHOLD` | 7 / 0.85 | media móvil para deriva lenta |

Además: **cualquier** regresión individual marca al menos WARNING (churn), aunque el
neto sea positivo. Con 40 casos, 1 caso = 2.5 pts — el tamaño del dataset define la
resolución de la métrica.

## Decisiones de arquitectura (con su porqué)

- **Prompts en YAML versionados por hash + versión declarada.** El campo `version` es
  legible pero se puede olvidar (nos pasó: cambiamos el prompt y el sistema reportó
  "v1 → v1"). El hash no puede mentir; la CLI avisa si detecta la inconsistencia.
- **Golden dataset en JSONL (git) / resultados en una base SQL (SQLite gitignored o
  Postgres).** Lo escrito a mano se revisa en PRs y quiere diffs limpios; lo generado
  se consulta y compara. El esquema evoluciona con migraciones de Alembic.
  El accuracy nunca se almacena: se deriva de los resultados (una sola fuente de verdad).
- **`temperature=0` + verificación de reproducibilidad.** Tres runs idénticos → suelo de
  ruido cero en local; cualquier delta es señal. (Las APIs cloud no garantizan esto:
  ahí habría que medir la varianza antes de fijar umbrales.)
- **Runner puro / persistencia aparte.** Un run se guarda completo en una transacción o
  no se guarda (una sesión por operación): sin runs a medias que envenenen el diff. Testeable sin BD.
- **Una sola interfaz para el LLM (`LLMClient` en `clients/llm/`).** Clasificador y judge
  comparten mecánica (schema de salida, métricas de llamada); cambiar de proveedor es un
  adaptador nuevo. Todos los clientes se construyen en `composition.py` a partir de la
  configuración tipada de `config.py`, con un transporte HTTP que los tests sustituyen.
- **LLM-as-judge solo para lo difuso.** La categoría se puntúa con match exacto; el
  resumen (donde no existe igualdad exacta) con rúbrica 1-5. `JUDGE__MODEL` permite
  separar el judge del modelo evaluado (self-preference bias).
- **Slow drift aparte de las regresiones por run.** La media móvil de 7 runs caza la
  degradación gradual que ningún diff individual dispara.

## Estructura

```
src/regression_detector/
├── domain/          reglas del gate, sin I/O: modelos, métricas, diff, política de Gate status
├── services/        casos de uso: evaluar una Variant, gatear un Candidate run, historial y drift
├── clients/         llm/ (LLMClient + adaptador Ollama) y notifiers/ (Slack, consola)
├── repositories/    archivos de la Suite, archivo de Baseline y Run history (SQLAlchemy)
├── db/              engine, tablas ORM y aplicación de las migraciones (en migrations/, fuera del paquete)
├── reporting/       reporte HTML y texto de la alerta
├── cli/             comandos: parsean, llaman a un caso de uso y eligen el código de salida
├── composition.py   composition root: settings -> clientes y casos de uso (make_*)
├── config.py        settings tipados (entorno + .env)
└── exceptions.py    raíz única de excepciones del proyecto
```

Las capas y sus imports permitidos (ADR-0001) están en `[tool.importlinter]` de
`pyproject.toml`; `make lint` y CI fallan si una capa importa en la dirección equivocada.

## CI/CD

`.github/workflows/eval.yml`: en PRs que tocan `suites/` o `src/` corre los
tests y después `compare-baseline` contra `baselines/baseline.json` (commiteado, porque
`results/` no viaja a CI). Sube el reporte como artifact, comenta el PR y **falla el
job si el estado es CRITICAL**. El prompt evaluado es el de versión más alta del repo.

Docker: `docker build -t regression-detector .` — el modelo NO va dentro de la imagen;
se conecta a un Ollama externo vía `LLM__OLLAMA_HOST`.
