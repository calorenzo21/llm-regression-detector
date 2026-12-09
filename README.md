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
prompts/*.yaml ──┐
                 ├─> runner ──> EvalRun ──> SQLite ──┐
data/*.jsonl ────┘   (40 casos, temp=0)              ├─> diff ──> status ──> reporte HTML
                                                     │            (ok/warn/critical)  + Slack
                                    run anterior ────┘            + exit code (gate de CI)
```

## Quickstart

Requisitos: [uv](https://docs.astral.sh/uv/) y [Ollama](https://ollama.com) con un modelo descargado (`ollama pull qwen2.5:7b`).

```bash
make setup                                                     # dependencias en Python 3.12 + git hooks
make help                                                      # lint, format, typecheck, test
make test                                                      # lógica pura + CLI end-to-end contra un Ollama falso
uv run regression-detector run --prompt prompts/classifier_v1.yaml --judge
uv run regression-detector history                             # runs guardados
```

Comandos: `run` · `history` · `drift` · `export-baseline` · `compare-baseline` (gate de CI).
Códigos de salida: `0` ok/warning · `2` crítico (bloquea merge).

## Cómo añadir casos al golden dataset

1. Añade una línea a `data/golden_dataset.jsonl` (un JSON por línea, campos de `DatasetCase`).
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
- **Golden dataset en JSONL (git) / resultados en SQLite (gitignored).** Lo escrito a
  mano se revisa en PRs y quiere diffs limpios; lo generado se consulta y compara.
  El accuracy nunca se almacena: se deriva de los resultados (una sola fuente de verdad).
- **`temperature=0` + verificación de reproducibilidad.** Tres runs idénticos → suelo de
  ruido cero en local; cualquier delta es señal. (Las APIs cloud no garantizan esto:
  ahí habría que medir la varianza antes de fijar umbrales.)
- **Runner puro / persistencia aparte.** Un run se guarda completo en una transacción o
  no se guarda (`with conn:`): sin runs a medias que envenenen el diff. Testeable sin BD.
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
├── models.py        contratos Pydantic de todo el dominio
├── config.py        settings tipados (entorno + .env) + política de severidad (classify_status)
├── exceptions.py    raíz única de excepciones del proyecto
├── composition.py   construye los clientes a partir de los settings (make_*)
├── clients/         llm/ (LLMClient + adaptador Ollama) y notifiers/ (Slack, consola)
├── loader.py        YAML/JSONL -> objetos validados + hash de contenido
├── classifier.py    el feature bajo test
├── judge.py         LLM-as-judge del resumen (rúbrica 1-5)
├── runner.py        corre el dataset completo -> EvalRun
├── metrics.py       accuracy/latencia/tokens/drift (lógica pura)
├── diff.py          comparación caso a caso entre runs
├── persistence.py   SQLite: runs + case_results (FK, transacciones)
├── report.py        diff en consola + reporte HTML autocontenido
├── alerts.py        contenido de la alerta; la entrega es de clients/notifiers
└── cli.py           orquestación: run/history/drift/export/compare
```

## CI/CD

`.github/workflows/eval.yml`: en PRs que tocan `prompts/`, `data/` o `src/` corre los
tests y después `compare-baseline` contra `baselines/baseline.json` (commiteado, porque
`results/` no viaja a CI). Sube el reporte como artifact, comenta el PR y **falla el
job si el estado es CRITICAL**. El prompt evaluado es el de versión más alta del repo.

Docker: `docker build -t regression-detector .` — el modelo NO va dentro de la imagen;
se conecta a un Ollama externo vía `LLM__OLLAMA_HOST`.
