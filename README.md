# Model Regression Detection System

Pipeline estilo CI/CD que evalúa un feature LLM (clasificador de emails de soporte)
contra un golden dataset verificado a mano en cada cambio de prompt o modelo,
compara caso a caso contra su Baseline commiteado, y bloquea el merge cuando detecta una
regresión crítica — incluso cuando el accuracy global *mejora*.

**El hallazgo que define el diseño:** en nuestro demo, una "optimización" del prompt
subió el accuracy global +2.5 pts… mientras hundía la categoría `general` 40 puntos
y rompía 2 casos que funcionaban. Un gate que solo mira el número global habría
aprobado ese deploy. Este no.

```
suites/<suite>/variant.yaml ┐
suites/<suite>/prompts      ├─> gate ──> Candidate run ──┐
suites/<suite>/*.jsonl      ┘   (40 casos x 3 repeats)   ├─> diff ──> Gate status ──> reportes HTML + JSON
                                                         │            (ok/warn/critical) + exit code (gate de CI)
                       suites/<suite>/baseline.json ─────┘
                                     ▲
                                     └── promote --run reports/<suite>.json (lo único que lo escribe)
```

## Quickstart

Requisitos: [uv](https://docs.astral.sh/uv/). La Variant de email-triage corre en Claude Haiku 5.5 por el API de
Anthropic y necesita la key en `LLM__ANTHROPIC_API_KEY`. Sin key, `variant.ollama.yaml` corre el mismo prompt en
[Ollama](https://ollama.com) local (`ollama pull qwen2.5:7b`).

```bash
make setup                                                     # dependencias en Python 3.12 + git hooks
make help                                                      # lint, format, typecheck, test
make test                                                      # unit, integración y CLI end-to-end, con cobertura (falla bajo 85%)
uv run regression-detector db upgrade                          # crea o migra el historial de runs
uv run regression-detector gate email-triage                   # gate de la Suite contra su Baseline
uv run regression-detector gate email-triage --variant suites/email-triage/variant.ollama.yaml   # lo mismo en Ollama, sin key
uv run regression-detector promote email-triage --run reports/email-triage.json   # ese Run pasa a ser el Baseline
uv run regression-detector history                             # runs guardados
```

Comandos: `gate` (gate de CI) · `promote` · `history` · `drift` · `db upgrade`.
Todos aceptan `--format json`, que deja en stdout solo el JSON del resultado, y `--verbose`,
que sube el nivel del log de diagnóstico, siempre en stderr.

El historial de runs vive en SQLite por defecto (`results/eval.db`); con
`DB__URL=postgresql+psycopg://usuario:clave@host:5432/base` pasa a Postgres sin tocar
código. `gate`, `history` y `drift` se niegan a usar una base sin
migrar y nombran `db upgrade` (`gate --no-history` no la toca). Los tests de Postgres levantan un contenedor con
testcontainers: sin Docker se saltan en local (en CI siempre corren). Con Colima,
exporta `TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE=/var/run/docker.sock`.
Códigos de salida de `gate`: `0` ok/warning · `1` crítico (bloquea merge) · `2` error de uso · `3` Promotion
requerida · `4` error de infraestructura. `promote`: `0` promovido · `1` rechazado (Run crítico, de otra
versión de la Suite o de otra Variant) · `2` error de uso · `4` no pudo escribir el Baseline o error inesperado.

## Cómo cambiar el Baseline (Promotion)

El Baseline de cada Suite es `suites/<suite>/baseline.json`, commiteado (ADR-0002), y solo lo
escribe `promote`:

1. `gate email-triage` evalúa la Variant de `variant.yaml` y escribe su JSON en `reports/email-triage.json`.
2. `promote email-triage --run reports/email-triage.json` convierte ese Candidate run en el Baseline.
   Rechaza un Run crítico (la Promotion no se salta el gate); uno stale, cuya Suite version
   ya no es la actual (cambió el Golden dataset o los Scorers desde que corrió): hay que volver a gatear;
   y uno de otra Variant que la declarada en `variant.yaml` (por ejemplo, de `gate --variant`), para que
   el Baseline describa siempre la Variant que shipea main.
3. Commitea `baseline.json` en el mismo PR que el cambio de Variant, para revisarlos juntos.

`baseline.json` lleva la versión de su schema. Un Baseline de otro schema (por ejemplo, uno promovido
antes de los repeats) no se compara: `gate` sale con `3` hasta que se promueve un Run nuevo.

## Cómo añadir casos al golden dataset

1. Añade una línea a `suites/email-triage/golden_dataset.jsonl` (un JSON por línea, campos de `DatasetCase`).
2. Las **etiquetas las decide un humano** — los emails pueden redactarse con LLM, pero
   la categoría esperada es una decisión de política del producto (los casos límite
   no tienen respuesta "objetiva": tienen la respuesta que TU routing necesita).
3. El `expected_difficulty` estratifica el reporte; `notes` documenta por qué el caso existe.
4. El dataset forma parte de la **Suite version** (hash de contenido). Tras cambiarlo, el
   Baseline deja de ser comparable (no se puede diffear contra otro examen): `gate` sale con
   `3` hasta que se promueve un Run nuevo (ver Promotion arriba).

## Repeats y Flaky cases

Los modelos alojados no son deterministas ni con `temperature=0`: una sola ejecución puede voltear un caso
sin que nada haya cambiado. Por eso cada Run, Baselines incluidos, ejecuta cada caso varias veces (ADR-0003).
Cada repeat es un voto; la categoría del caso es la que vota la mayoría, y un caso sin mayoría falla.

Un caso cuyos repeats no coinciden es un **Flaky case**. El texto, el JSON, el HTML y el comentario del PR
lo listan con sus votos en el Baseline y en el Candidate run, para que la inestabilidad se vea en vez de
promediarse. Una regresión en un Flaky case puede subir el Gate status a WARNING, nunca a CRITICAL (ver umbrales).

`repeats` va en el `suite.yaml` (default 3) y no cambia la Suite version: cambiarlo no pide Promotion.
Los casos corren en paralelo, con como mucho `LLM__CONCURRENCY` llamadas en vuelo (default 8), contando
cada repeat; el orden de los casos en los reportes es siempre el del Golden dataset.

## Cómo ajustar los umbrales

En `thresholds` del `suite.yaml` de cada Suite, en puntos porcentuales. Cambiarlos no cambia la
Suite version, así que el Baseline sigue siendo comparable:

| Umbral | Default | Significado |
|---|---|---|
| `warning` | 3 | caída global que marca WARNING |
| `critical` | 8 | caída global que marca CRITICAL |
| `category_collapse` | 25 | caída de UNA categoría que es CRITICAL aunque el global suba |

La deriva lenta se configura por entorno (ver `.env.example`): `DRIFT_WINDOW` / `DRIFT_THRESHOLD`
(7 / 0.85), media móvil sobre el historial de runs.

Además: **cualquier** regresión individual marca al menos WARNING (churn), aunque el
neto sea positivo. Con 40 casos, 1 caso = 2.5 pts — el tamaño del dataset define la
resolución de la métrica.

Las regresiones en Flaky cases nunca bloquean: si una caída global o un Category collapse pasa su
umbral crítico solo por ellas, la señal mantiene su valor y su umbral pero marca WARNING, y lo dice.

## Latencia, tokens y coste (Footprint)

Cada Run guarda la latencia y los tokens de cada llamada, y cada repeat de un caso es una llamada.
`gate` muestra su **Footprint** (latencia
p50/p95, tokens totales y coste estimado) en texto, JSON y HTML, con su delta contra el del Baseline.
El Footprint **nunca cambia el Gate status**: informa, no bloquea.

El coste estimado sale del `price` del `variant.yaml`, en USD por millón de tokens de entrada y de salida.
Queda fuera del Variant fingerprint, así que cambiar solo el precio no pide Promotion:

```yaml
price:                      # Claude Haiku 5.5, prompts de hasta 100K tokens
  input_usd_per_mtok: 0.10
  output_usd_per_mtok: 0.50
```

`variant.ollama.yaml` declara precio 0: Ollama local no cobra por token.

Sin `price`, o si alguna llamada no informó sus tokens, el coste sale `unavailable`.

## Decisiones de arquitectura (con su porqué)

- **Prompts en YAML versionados por hash + versión declarada.** El campo `version` es
  legible pero se puede olvidar (nos pasó: cambiamos el prompt y el sistema reportó
  "v1 → v1"). El hash no puede mentir: el Variant fingerprint hashea el contenido del
  prompt, no su nombre de archivo ni su `version`.
- **Golden dataset en JSONL (git) / resultados en una base SQL (SQLite gitignored o
  Postgres).** Lo escrito a mano se revisa en PRs y quiere diffs limpios; lo generado
  se consulta y compara. El esquema evoluciona con migraciones de Alembic.
  El accuracy nunca se almacena: se deriva de los resultados (una sola fuente de verdad).
- **Cada caso se repite y vota (ADR-0003).** Con Ollama local y `temperature=0`, tres runs
  idénticos daban ruido cero; las APIs alojadas no lo garantizan, y un gate que bloquea por ruido
  acaba saltándose. El voto mayoritario absorbe el ruido, y los Flaky cases avisan sin bloquear.
- **Runner puro / persistencia aparte.** Un run se guarda completo en una transacción o
  no se guarda (una sesión por operación): sin runs a medias que envenenen el diff. Testeable sin BD.
- **Una sola interfaz para el LLM (`LLMClient` en `clients/llm/`).** Clasificador y judge
  comparten mecánica (schema de salida, métricas de llamada); cambiar de proveedor es un
  adaptador nuevo. Todos los clientes se construyen en `composition.py` a partir de la
  configuración tipada de `config.py`, con un transporte HTTP que los tests sustituyen.
- **LLM-as-judge solo para lo difuso.** La categoría se puntúa con match exacto; el
  resumen (donde no existe igualdad exacta) con rúbrica 1-5. `JUDGE__MODEL` permite
  separar el judge del modelo evaluado (self-preference bias). Hoy ningún comando lo
  ejecuta: vuelve al gate como Scorer de la Suite.
- **Slow drift aparte de las regresiones por run.** La media móvil de 7 runs caza la
  degradación gradual que ningún diff individual dispara.

## Estructura

```
src/regression_detector/
├── domain/          reglas del gate, sin I/O: modelos, métricas, diff, política de Gate status
├── services/        casos de uso: evaluar una Variant, gatear un Candidate run, promoverlo, historial y drift
├── clients/         llm/ (LLMClient + adaptadores Anthropic y Ollama) y notifiers/ (Slack, consola)
├── repositories/    archivos de la Suite, archivo de Baseline y Run history (SQLAlchemy)
├── db/              engine, tablas ORM y aplicación de las migraciones (en migrations/, fuera del paquete)
├── reporting/       reportes HTML y JSON del gate
├── cli/             comandos: parsean, llaman a un caso de uso y eligen el código de salida
├── composition.py   composition root: settings -> clientes y casos de uso (make_*)
├── config.py        settings tipados (entorno + .env)
└── exceptions.py    raíz única de excepciones del proyecto
```

Las capas y sus imports permitidos (ADR-0001) están en `[tool.importlinter]` de
`pyproject.toml`; `make lint` y CI fallan si una capa importa en la dirección equivocada.

## CI/CD

`.github/workflows/eval.yml`: en PRs que tocan `suites/` o `src/` corre
`gate email-triage --no-history` sobre la Variant declarada en `variant.yaml`, contra
`suites/email-triage/baseline.json` (commiteado, porque `results/` no viaja a CI). Sube los
reportes como artifact, comenta el PR y **falla el job con cualquier salida distinta de 0**:
crítico, Promotion requerida o error de infraestructura. Lint, tests y el build de la imagen Docker corren
aparte, en `ci.yml`.

La Variant corre en Anthropic con el secret `ANTHROPIC_API_KEY` del repo, que solo recibe el paso del gate,
como `LLM__ANTHROPIC_API_KEY`. Sin el secret (aún no añadido, o un PR desde un fork) el job no hace ningún Run:
lo avisa con un warning y en el comentario del PR, y pasa, porque no decidió nada.

Docker: la imagen trae el CLI y sus migraciones y corre como usuario no root (uid 1000). No lleva Suites, modelo
ni secretos: las Suites se montan en `/app/suites` y la key se pasa al correr (`-e LLM__ANTHROPIC_API_KEY`, sin
valor, toma la del shell). En Linux con un uid distinto de 1000, añade `--user "$(id -u):$(id -g)"`.

```bash
docker build -t regression-detector .
mkdir -p reports
docker run --rm -e LLM__ANTHROPIC_API_KEY -v "$PWD/suites:/app/suites:ro" -v "$PWD/reports:/app/reports" \
  regression-detector gate email-triage --no-history
```

`compose.yaml` añade Postgres para el historial de runs: cada `docker compose run` del detector espera a Postgres
y aplica `db upgrade` antes del comando. La key sale del shell o del `.env` del repo.

```bash
docker compose run --rm detector gate email-triage             # db upgrade y luego gate; el Run queda en Postgres
docker compose run --rm detector history
docker compose down                                            # con -v borra también el historial
```
