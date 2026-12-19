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
suites/<suite>/*.jsonl      ┘   (40 casos x repeats)     ├─> diff ──> Gate status ──> reportes HTML + JSON + Markdown
                                                         │            (ok/warn/critical) + exit code (gate de CI)
                       suites/<suite>/baseline.json ─────┘
                                     ▲
                                     └── promote --run reports/<suite>.json (lo único que lo escribe;
                                         en un PR, lo corre el label promote-baseline)
```

## Quickstart

Requisitos: [uv](https://docs.astral.sh/uv/) y [Ollama](https://ollama.com) con los modelos de email-triage
descargados: el de su Variant y el de su Judge (`ollama pull qwen2.5:7b && ollama pull llama3.2:3b`).
Una Variant o un Judge con `provider: anthropic` corren en el API de Anthropic y necesitan la key en
`LLM__ANTHROPIC_API_KEY`.

```bash
make setup                                                     # dependencias en Python 3.12 + git hooks
make help                                                      # lint, format, typecheck, test
make test                                                      # unit, integración y CLI end-to-end, con cobertura (falla bajo 85%)
uv run regression-detector db upgrade                          # crea o migra el historial de runs
uv run regression-detector gate email-triage                   # gate de la Suite contra su Baseline
uv run regression-detector promote email-triage --run reports/email-triage.json   # ese Run pasa a ser el Baseline
uv run regression-detector history                             # runs guardados
uv run regression-detector drift promotion email-triage        # tendencia de los Baselines (Promotion drift)
```

Comandos: `gate` (gate de CI) · `promote` · `history` · `drift provider` (Provider drift) · `drift promotion`
(Promotion drift) · `db upgrade`.
Todos aceptan `--format json`, que deja en stdout solo el JSON del resultado, y `--verbose`,
que sube el nivel del log de diagnóstico, siempre en stderr.

El historial de runs vive en SQLite por defecto (`results/eval.db`); con
`DB__URL=postgresql+psycopg://usuario:clave@host:5432/base` pasa a Postgres sin tocar
código. `gate`, `drift provider` y `history` se niegan a usar una base sin
migrar y nombran `db upgrade` (con `--no-history`, `gate` y `drift provider` no la tocan). Los tests de Postgres levantan un contenedor con
testcontainers: sin Docker se saltan en local (en CI siempre corren). Con Colima,
exporta `TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE=/var/run/docker.sock`.
Códigos de salida de `gate`: `0` ok/warning · `1` crítico (bloquea merge) · `2` error de uso · `3` Promotion
requerida · `4` error de infraestructura, como un proveedor que sigue fallando tras los reintentos (sin decisión
del gate). `promote`: `0` promovido · `1` rechazado (Run incompleto, crítico, de otra versión de la Suite o de otra
Variant) · `2` error de uso · `4` no pudo escribir el Baseline o error inesperado. `drift provider`: `0` con
cualquier Gate status, porque el drift nunca bloquea · `2` error de uso (sin Baseline comparable, o con el prompt
cambiado desde él) · `4` error de infraestructura, Incomplete run incluido, o una alerta que Slack no aceptó.
`drift promotion`: `0` con cualquier tendencia · `2` error de uso (fuera de un repo git, o en un clon shallow,
cuyo historial está cortado) · `4` una alerta que Slack no aceptó o un error inesperado.

## Cómo cambiar el Baseline (Promotion)

El Baseline de cada Suite es `suites/<suite>/baseline.json`, commiteado (ADR-0002), y solo lo
escribe `promote`:

1. `gate email-triage` evalúa la Variant de `variant.yaml` y escribe su JSON en `reports/email-triage.json`.
2. `promote email-triage --run reports/email-triage.json` convierte ese Candidate run en el Baseline.
   Rechaza un Incomplete run, al que un fallo del proveedor dejó sin decisión del gate; un Run crítico (la
   Promotion no se salta el gate); uno stale, cuya Suite version
   ya no es la actual (cambió el Golden dataset o los Scorers, el Judge incluido, desde que corrió): hay que volver
   a gatear;
   y uno de otra Variant que la declarada en `variant.yaml` (por ejemplo, de `gate --variant`), para que
   el Baseline describa siempre la Variant que shipea main.
3. Commitea `baseline.json` en el mismo PR que el cambio de Variant, para revisarlos juntos.

En un PR, el label `promote-baseline` hace los tres pasos en CI: promueve el Run que el gate registró para el
commit head del PR y commitea `baseline.json` en la rama del PR (ver `promote-baseline.yml` en CI/CD).

Conviene que el Baseline de email-triage salga de un Run de CI, como el que promueve el label, para que el
Footprint del comentario del PR compare latencias en el mismo hardware (en local salen ~30 s más bajas por llamada).
El actual salió de un Run local, el que añadió el Judge, así que hasta que se re-promueva desde CI el Footprint
muestra la CPU del runner como latencia de más; la latencia no es una Signal, y la decisión del gate no cambia. Para
promover a mano un Run de CI, descarga el artifact `eval-report` del job y pásale su JSON a `promote`:

```bash
gh run download <run-id> -n eval-report -D /tmp/eval-report
uv run regression-detector promote email-triage --run /tmp/eval-report/email-triage.json
```

`baseline.json` lleva la versión de su schema. Un Baseline de otro schema (por ejemplo, uno promovido
antes de los repeats) no se compara: `gate` sale con `3` hasta que se promueve un Run nuevo. Los campos opcionales
no cambian el schema: un Baseline sin scores del Judge se lee sin media del Judge.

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
email-triage declara 1: su Variant de Ollama a `temperature=0` responde siempre igual, y en el CPU del runner de
CI cada repeat suma ~20 min. Una Variant no determinista, como una de un API alojada, necesita 3.
Los casos corren en paralelo, con como mucho `LLM__CONCURRENCY` llamadas en vuelo (default 8), contando
cada repeat; el orden de los casos en los reportes es siempre el del Golden dataset.

## El Judge

La categoría se puntúa con match exacto, pero el resumen no tiene igualdad exacta: un LLM con rúbrica, el **Judge**,
lo puntúa de 1 a 5 contra el resumen de referencia. Es un Scorer de la Suite, declarado en su `suite.yaml` con su
rúbrica, su provider y su modelo (por defecto `anthropic` y `claude-sonnet-5-5`):

```yaml
scorers:
  category: exact-match
  judge:
    provider: ollama
    model: llama3.2:3b
    rubric: |
      Eres un evaluador estricto de resúmenes...
```

email-triage lo declara en Ollama mientras CI no tenga una key de Anthropic: `llama3.2:3b` es de otra familia que el
`qwen2.5:7b` de su Variant y cabe en el CPU del runner.

- **Forma parte de la Suite version.** Cambiar la rúbrica, el provider o el modelo cambia lo que se mide: los scores
  de otro Judge no se comparan con los del Baseline, y `gate` sale con `3` hasta que se promueve un Run nuevo. Un
  Judge en otro modelo que el de la Variant evita que el modelo puntúe sus propios resúmenes (self-preference).
- **Corre en cada Run** de una Suite que lo declara, sin flag. Una Suite sin `judge` no tiene Judge.
- **Una llamada por caso y Run**, sobre el resumen del primer repeat que votó la categoría de la mayoría. Un caso sin
  mayoría no tiene ese resumen y queda sin puntuar, igual que uno cuyo veredicto no parsea; el log avisa (WARNING) de
  cada uno. La **media del Judge** se toma sobre los casos puntuados.
- Una caída de la media de `judge_mean_warning` o más (0.3 en la escala 1-5) marca WARNING, y de
  `judge_mean_critical` o más (0.6) bloquea, aunque todos los casos pasen (ver umbrales).
- `JUDGE__TIMEOUT_SECONDS` y `JUDGE__CONCURRENCY` son sus únicos ajustes de entorno: cuánto puede tardar una llamada
  y cuántas tiene en vuelo, aparte de las de la Variant. Reintenta como la Variant, y si agota los reintentos el Run
  para sin decisión, como cualquier fallo del proveedor.

La media del Judge y su delta contra el Baseline salen en el texto, el JSON y el HTML; cada caso guarda su score en
`baseline.json` y en el historial, donde `history` muestra la media de cada Run.

## Fallos del proveedor y votos inválidos

Ningún fallo del proveedor produce un veredicto falso: o el caso recibe su voto, o el gate no decide.

- **Una respuesta que no vale es un Invalid vote.** Si no parsea en el schema, nombra una categoría que la Suite
  no declara, o el modelo se niega a responder, el repeat vota "ninguna categoría": cuenta en contra del caso y el
  Run sigue. Conserva la latencia y los tokens de su llamada, así que el Footprint no pierde datos. El texto, el
  JSON y el HTML listan los casos con votos inválidos, y el log avisa (WARNING) de por qué es inválido cada uno.
- **Lo que puede pasar se reintenta.** Un timeout, una conexión cortada y un HTTP 408, 429 o 5xx se reintentan
  hasta `LLM__MAX_RETRIES` veces (default 3), con un backoff que empieza en `LLM__RETRY_BASE_DELAY_SECONDS`
  (default 1) y se dobla hasta `LLM__RETRY_MAX_DELAY_SECONDS` (default 60), la mitad al azar para que las llamadas
  que fallaron juntas no reintenten juntas. Un `Retry-After` del proveedor sustituye al backoff y se espera exacto;
  si pide más que el tope, se deja de reintentar. Lo demás (un 404, una key rechazada) no se reintenta. Vale para
  los dos adaptadores y para el Judge.
- **Si los reintentos se agotan, el Run para sin decisión.** `gate` sale con `4` y dice cuántos casos llegó a
  puntuar. Esos casos quedan como **Incomplete run** en `reports/<suite>.json` (sin Gate status ni HTML) y en el
  historial, y `reports/<suite>.md` explica que no hubo decisión y qué la paró; `history` lo marca y `promote`
  lo rechaza. Un Run que no puntuó ningún caso no guarda nada. `gate` borra sus reportes
  anteriores antes de la primera llamada, para que ninguno de un gate previo afirme un Gate status tras un `4`.
- Una respuesta de Anthropic cortada por el `MAX_TOKENS` del adaptador para el Run: es un límite de
  configuración, no la calidad de la Variant.

## Cómo ajustar los umbrales

En `thresholds` del `suite.yaml` de cada Suite: los de accuracy en puntos porcentuales, y se disparan al pasarlos;
los del Judge en la escala 1-5, y se disparan al alcanzarlos. Cambiarlos no cambia la Suite version, así que el
Baseline sigue siendo comparable:

| Umbral | Default | Significado |
|---|---|---|
| `warning` | 3 | caída global que marca WARNING |
| `critical` | 8 | caída global que marca CRITICAL |
| `category_collapse` | 25 | caída de UNA categoría que es CRITICAL aunque el global suba |
| `judge_mean_warning` | 0.3 | caída de la media del Judge que marca WARNING |
| `judge_mean_critical` | 0.6 | caída de la media del Judge que es CRITICAL aunque todos los casos pasen |

El Promotion drift se configura en el bloque `promotion_drift` del mismo `suite.yaml` (ver abajo), que
tampoco cambia la Suite version.

Además: **cualquier** regresión individual marca al menos WARNING (churn), aunque el
neto sea positivo. Con 40 casos, 1 caso = 2.5 pts — el tamaño del dataset define la
resolución de la métrica.

Las regresiones en Flaky cases nunca bloquean: si una caída global o un Category collapse pasa su
umbral crítico solo por ellas, la señal mantiene su valor y su umbral pero marca WARNING, y lo dice. La caída de la
media del Judge no depende de las regresiones, así que los Flaky cases no la suavizan.

## Promotion drift

Cada Promotion pasa el gate, pero una serie de Promotions que pierden 2.5 pts cada una no la para ninguna:
eso es **Promotion drift**. `drift promotion email-triage` lee los Baselines del historial git de
`suites/email-triage/baseline.json` (un Baseline por cada commit que lo cambió, siguiendo los primeros padres:
en main, uno por PR mergeado) y mide cuánto cayó el accuracy del más antiguo al más nuevo de la ventana
(ADR-0006):

```yaml
promotion_drift:
  window: 7       # los últimos 7 Baselines, el actual incluido
  threshold: 8    # una caída de más de 8 pts entre ellos es Promotion drift
```

La tendencia solo compara Baselines de la misma Suite version: arranca de nuevo cuando cambia el Golden dataset o
los Scorers. Con menos de dos Baselines no hay tendencia, y el comando dice por qué. El umbral por defecto es el
crítico del gate, así que ninguna Promotion que pasó el gate es drift por sí sola. Necesita el historial entero:
en un clon shallow sale con `2` y pide `fetch-depth: 0`. Como `drift provider`, avisa a Slack (o a la consola),
nunca bloquea, y escribe la tendencia en `reports/<suite>.promotion-drift.md`.

## Latencia, tokens y coste (Footprint)

Cada Run guarda la latencia y los tokens de cada llamada, y cada repeat de un caso es una llamada.
`gate` muestra su **Footprint** (latencia
p50/p95, tokens totales y coste estimado) en texto, JSON y HTML, con su delta contra el del Baseline.
El Footprint **nunca cambia el Gate status**: informa, no bloquea.

El coste estimado sale del `price` del `variant.yaml`, en USD por millón de tokens de entrada y de salida.
Queda fuera del Variant fingerprint, así que cambiar solo el precio no pide Promotion:

```yaml
price:
  input_usd_per_mtok: 0     # Ollama local no cobra por token
  output_usd_per_mtok: 0
```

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
- **Runner puro / persistencia aparte.** Un run se guarda en una transacción (una sesión por
  operación). Uno que un fallo del proveedor detuvo se guarda marcado como incompleto, con los casos que
  llegó a puntuar, y nunca se gatea ni se promueve: sin runs a medias que envenenen el diff. Testeable sin BD.
- **Una sola interfaz para el LLM (`LLMClient` en `clients/llm/`).** Clasificador y judge
  comparten mecánica (schema de salida, métricas de llamada, reintentos); cambiar de proveedor es un
  adaptador nuevo. Todos los clientes se construyen en `composition.py` a partir de la
  configuración tipada de `config.py`, con un transporte HTTP que los tests sustituyen.
- **LLM-as-judge solo para lo difuso.** La categoría se puntúa con match exacto; el
  resumen (donde no existe igualdad exacta) con rúbrica 1-5. El Judge es un Scorer de la
  Suite, con su provider y su modelo en `suite.yaml`, así que entra en la Suite version: un
  Judge distinto nunca mezcla sus scores con los del Baseline. Corre en otro modelo que la
  Variant (self-preference bias).
- **Promotion drift sobre los Baselines de git (ADR-0006).** Una serie de Promotions pequeñas puede
  degradar la Suite sin que ningún diff individual lo dispare; los Baselines del historial de `baseline.json`
  son lo único aprobado y mergeado, así que la tendencia se mide sobre ellos y no sobre el historial de runs.

## Estructura

```
src/regression_detector/
├── domain/          reglas del gate, sin I/O: modelos, métricas, diff, política de Gate status
├── services/        casos de uso: evaluar una Variant, gatear un Candidate run, promoverlo, historial y drift
├── clients/         llm/ (LLMClient + adaptadores Anthropic y Ollama) y notifiers/ (Slack, consola)
├── repositories/    archivos de la Suite, archivo de Baseline y Run history (SQLAlchemy)
├── db/              engine, tablas ORM y aplicación de las migraciones (en migrations/, fuera del paquete)
├── reporting/       reportes HTML, JSON y Markdown del gate y de la tendencia de los Baselines; alertas de drift
├── cli/             comandos: parsean, llaman a un caso de uso y eligen el código de salida
├── composition.py   composition root: settings -> clientes y casos de uso (make_*)
├── config.py        settings tipados (entorno + .env)
└── exceptions.py    raíz única de excepciones del proyecto
```

Las capas y sus imports permitidos (ADR-0001) están en `[tool.importlinter]` de
`pyproject.toml`; `make lint` y CI fallan si una capa importa en la dirección equivocada.

## CI/CD

`.github/workflows/eval.yml`: por ahora corre a demanda, porque una Run tarda 16-27 min en el CPU del runner; se
lanza sobre una rama con `gh workflow run eval-regression-gate --ref <rama>`. El trigger `pull_request` queda
comentado y listo para activarse, sin `paths`: un filtro de paths a nivel de workflow dejaría pendiente para siempre
un check requerido, así que el filtro va dentro del job.

- **Filtro de paths:** el primer paso compara la rama con su base (`origin/main` en una corrida manual). Si no
  cambió ninguna Suite, prompt ni código LLM (la lista está en `GATED_PATHS`), el job pasa y dice "No evaluation
  needed". Un PR de un fork se salta la evaluación con un aviso visible.
- **Gate:** corre `gate email-triage --no-history` sobre la Variant declarada en `variant.yaml`, con el Judge que
  declara `suite.yaml` (descarga los modelos de Ollama de los dos), contra `suites/email-triage/baseline.json`
  (commiteado, porque `results/` no viaja a CI).
- **Reporte:** el Markdown que escribe `gate` (`reports/email-triage.md`: Gate status y Signals, tabla por categoría,
  Regressions, Improvements, Flaky cases, Judge mean y Footprint) va a un único comentario del PR, que cada corrida
  actualiza en vez de duplicar, y al step summary del job. Si el PR cambia `baseline.json` (una Promotion), el
  comentario añade la tendencia de los Baselines, el nuevo incluido, que escribe `drift promotion`. Los reportes
  se suben como artifact `eval-report`, aunque el job falle.
- **Resultado:** el job sigue al exit code de `gate`. `0` pasa; `1` falla como bloqueado, `2` como error de uso,
  `3` con "Promotion required: add the `promote-baseline` label" y `4` como error de infraestructura.

Lint, tests y el build de la imagen Docker corren aparte, en `ci.yml`, en cada PR.

`.github/workflows/promote-baseline.yml`: el label `promote-baseline` en un PR promueve su último Candidate run y
commitea el Baseline en la rama del PR, para que el cambio de Variant y su Baseline se revisen y se mergeen juntos
(ADR-0002).

- **El Run:** el que registró el gate (`eval.yml`) para el commit head del PR, en su artifact `eval-report`. Si un
  run del gate de ese commit sigue en curso, el job lo espera; si el commit no tiene ninguno, el job corre el gate
  él mismo (16-27 min más).
- **La decisión:** `promote`, contra la Suite y la Variant del head. Un Run rechazado (incompleto, stale o crítico)
  hace fallar el job, y un comentario del PR, que cada Promotion actualiza, dice por qué.
- **El commit:** solo `baseline.json`, con un mensaje en inglés y sin trailers. Su autor es quien puso el label,
  que así queda en el historial como quien aprobó el Baseline; lo commitea y lo empuja una GitHub App. Si la rama se
  movió desde que se puso el label, el push se rechaza: hay que volver a ponerlo.
- **Los checks del commit nuevo:** un push con `GITHUB_TOKEN` no dispara workflows, y el de la App sí, así que
  `ci.yml` (y el gate, cuando corra en cada PR) corren sobre el commit de Promotion como en cualquier push
  (ADR-0005).
- **El label:** el job lo quita al terminar, salga como salga, para poder ponerlo otra vez tras más pushes.
- **Forks:** no se soportan. Su token es de solo lectura y no reciben secrets, así que el job falla y lo dice.

La App se configura una vez:

1. Créala en <https://github.com/settings/apps/new>: cualquier nombre libre, la URL del repo como Homepage URL,
   **Webhook > Active** desmarcado y, en *Repository permissions*, **Contents: Read and write**; instalable solo en
   tu cuenta.
2. Anota su **App ID**, genera una private key (se descarga un `.pem`) e instálala solo en este repo (*Install App >
   Only select repositories*).
3. Guarda el ID como variable y la key como secret, y borra el `.pem`:
   ```bash
   gh variable set PROMOTE_APP_ID --body <App ID>
   gh secret set PROMOTE_APP_PRIVATE_KEY < <archivo>.pem
   ```
4. Crea el label: `gh label create promote-baseline --color 0e8a16 --description "Promote this PR's Candidate run to the Baseline"`.

`.github/workflows/nightly-drift.yml`: cada noche, y a demanda con `gh workflow run nightly-drift --ref main`,
corre `drift provider --no-history` sobre main para cada Suite de `suites/`. Ese comando vuelve a correr la Variant
que registra el `baseline.json` y la gatea contra él: nada cambió en el repo, así que un Gate status distinto de ok
es **Provider drift**, el proveedor cambiando el modelo detrás del mismo nombre. Después corre `drift promotion`
para cada Suite, aunque Provider drift no haya terminado: lee el historial completo (el checkout usa
`fetch-depth: 0`) y escribe la tendencia en el step summary. Con drift de cualquiera de los dos tipos, el comando
avisa a Slack (el secret `SLACK_WEBHOOK_URL`; sin él, la alerta queda en el log) y el workflow abre un issue con el
label `drift`, o comenta en el que ya esté abierto. El job solo falla si un check no pudo terminar.

Docker: la imagen trae el CLI y sus migraciones y corre como usuario no root (uid 1000). No lleva Suites, modelo
ni secretos: las Suites se montan en `/app/suites` y el contenedor llega al Ollama de esta máquina en
`host.docker.internal`. En Linux, añade `--add-host=host.docker.internal:host-gateway`, y con un uid distinto de
1000, `--user "$(id -u):$(id -g)"`. Una Variant o un Judge de Anthropic necesitan además
`-e LLM__ANTHROPIC_API_KEY`, que sin valor toma la key del shell.

```bash
docker build -t regression-detector .
mkdir -p reports
docker run --rm -e LLM__OLLAMA_HOST=http://host.docker.internal:11434 \
  -v "$PWD/suites:/app/suites:ro" -v "$PWD/reports:/app/reports" \
  regression-detector gate email-triage --no-history
```

`compose.yaml` añade Postgres para el historial de runs: cada `docker compose run` del detector espera a Postgres
y aplica `db upgrade` antes del comando. Llega al Ollama de esta máquina salvo que `LLM__OLLAMA_HOST` nombre otro;
la key de Anthropic, si una Variant o un Judge la necesitan, sale del shell o del `.env` del repo.

```bash
docker compose run --rm detector gate email-triage             # db upgrade y luego gate; el Run queda en Postgres
docker compose run --rm detector history
docker compose down                                            # con -v borra también el historial
```
