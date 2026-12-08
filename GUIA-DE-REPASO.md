# Guía de repaso — Model Regression Detection System

> Cómo estudiar este proyecto hasta poder defenderlo en una entrevista.
> Tú construiste ~70% de este código a mano; el cierre (judge, reporte, alertas,
> CLI, CI, tests) siguió tus mismos patrones. Esta guía te lleva por todo en orden.

## Cómo usar esta guía

Tres pasadas, de menos a más profundidad:
1. **Pasada de mapa** (30 min): lee la sección "El flujo completo" y corre los comandos.
2. **Pasada de código** (2-3 h): lee los módulos en el orden indicado, respondiendo
   las preguntas de cada uno ANTES de seguir. Si no sabes una, ahí hay hueco.
3. **Pasada de entrevista** (1 h): cierra el IDE y responde las preguntas finales en voz alta.

---

## El flujo completo en una historia

1. El **prompt** vive en `prompts/*.yaml` — es el "código" bajo CI. Se versiona doble:
   `version` declarada (legible) + hash del contenido (no puede mentir).
2. El **golden dataset** (`data/golden_dataset.jsonl`) son 40 emails con su respuesta
   correcta decidida por un humano. Es el examen. Su versión también es un hash.
3. El **runner** toma prompt + dataset, llama al clasificador caso a caso
   (temperatura 0 → determinista) y opcionalmente puntúa cada resumen con el
   **judge**. Produce un `EvalRun` completo en memoria.
4. La **persistencia** guarda el run en SQLite en una transacción (o entra entero
   o no entra), y recupera el run anterior.
5. El **diff** empareja los casos por `case_id` y separa: regresiones (✓→✗),
   mejoras (✗→✓), delta global y delta por categoría.
6. La **política** (`classify_status`) convierte el diff en OK/WARNING/CRITICAL —
   incluyendo las dos reglas anti-engaño: churn (cualquier regresión ≥ WARNING) y
   colapso de categoría (una categoría cae >25 pts = CRITICAL aunque el global suba).
7. **Reporte y alertas**: HTML con lado-a-lado y tendencia; Slack o consola.
8. **CI**: en cada PR que toca prompts, `compare-baseline` corre todo esto contra el
   baseline commiteado y devuelve exit code 2 si es crítico → merge bloqueado.

Córrelo ahora:
```bash
uv run pytest tests/ -q
uv run regression-detector history
uv run regression-detector run --prompt prompts/classifier_v1.yaml
open reports/eval-report-*.html
```

---

## Orden de lectura del código (con preguntas de autoevaluación)

### 1. `models.py` — el vocabulario del sistema
Todo lo demás importa de aquí. Repasa cada modelo y su porqué.
- ¿Por qué `Category` es `StrEnum` y qué te regala eso en Ollama, SQLite y los f-strings?
- ¿Por qué `CaseResult` guarda `expected_*` Y `predicted_*`? ¿Cuál de los dos es "la
  versión vieja" en un diff? (Trampa: ninguno — la vieja es el `predicted` del run anterior.)
- ¿Por qué `EvalRun` guarda modelo, prompt_version, prompt_hash Y dataset_version?
  (Las tres variables que mueven la métrica; sin ellas no hay atribución de causa.)
- ¿Por qué NO existe un campo `accuracy` en `EvalRun`?

### 2. `loader.py` + `config.py` — artefactos y política
- ¿Qué bug de la vida real resuelve `file_hash`? (Pista: "v1 → v1".)
- ¿Por qué `classify_status` puede devolver CRITICAL con un delta global POSITIVO?
  Explica las dos reglas que lo hacen posible y qué demo las motivó.
- ¿Por qué los umbrales se leen del entorno y no están hardcodeados? (12-factor.)

### 3. `llm.py` — el refactor R1 de tu hoja de ruta
- Este módulo existe porque el judge iba a repetir la mecánica del clasificador.
  ¿Qué costaría hoy soportar OpenAI además de Ollama? ¿Qué archivos tocarías?
- ¿Qué hace `format=output_model.model_json_schema()` y por qué el mismo modelo
  Pydantic "guía" la salida Y la valida al volver?

### 4. `classifier.py` + `judge.py` — las dos llamadas al LLM
- ¿Por qué los few-shots son pares user/assistant y el `content` del assistant es JSON?
- ¿Por qué la categoría se evalúa con match exacto pero el resumen necesita un judge?
- ¿Qué es el self-preference bias y qué mitigación ofrece el sistema?
- ¿Por qué el judge devuelve `None` en vez de reventar si el score no valida?

### 5. `runner.py` + `metrics.py` — ejecución y cálculo
- ¿Por qué el runner NO guarda en la BD? (Tres razones; la más fuerte es la atomicidad.)
- ¿Por qué el `run_id` se genera al PRINCIPIO del runner?
- En `accuracy`, explica el patrón "filtro opcional con centinela None" y el
  cortocircuito del `or`.
- ¿Qué caza `detect_drift` que el diff run-a-run no puede ver?

### 6. `persistence.py` — SQLite bien usado
- ¿Qué hace `with conn:` y qué escenario de corrupción hace imposible?
- ¿Por qué `PRAGMA foreign_keys = ON` en cada conexión? ¿Qué pasaría sin él al borrar un run?
- ¿Por qué `ORDER BY timestamp` funciona siendo el timestamp TEXT? ¿Qué condición
  (zona horaria) lo sostiene?
- En `get_run_summaries`, ¿por qué el accuracy se calcula con `AVG(c.success)` en vez
  de leerse de una columna?

### 7. `diff.py` — el corazón
- ¿Por qué el guard de `dataset_version` mata dos pájaros? (Peras/manzanas + KeyError.)
- ¿Por qué `CaseDiff` lleva el PAR (prev, current) y no solo el caso actual?
- Deriva a mano: con 40 casos, 3 mejoras y 1 regresión, ¿cuánto es el delta global?

### 8. `report.py` + `alerts.py` + `cli.py` — presentación y orquestación
- ¿Por qué "pts" (puntos porcentuales) y no "%" en los deltas?
- ¿Qué información pone la cabecera del diff y por qué es LA pregunta del sistema?
  ("¿qué cambió que pudo causar esto?")
- En la CLI: ¿por qué `previous` se recupera ANTES de guardar `current`?
- ¿Qué detecta `_check_prompt_consistency` y de qué error tuyo real nace?

### 9. `tests/` — la red de seguridad
- ¿Por qué los 26 tests corren en 0.02s? ¿Qué decisión de arquitectura lo permite?
- Mira `test_critical_por_colapso_de_categoria_con_global_positivo`: es TU demo A
  convertido en test permanente. ¿Por qué eso es valioso?
- ¿Qué hace `connect(':memory:')`?

### 10. CI/CD — `.github/workflows/eval.yml` + `Dockerfile`
- ¿Por qué CI compara contra `baselines/baseline.json` commiteado y no contra la BD?
- ¿Cómo bloquea el merge exactamente? (exit code 2 → job rojo → status check requerido.)
- En el Dockerfile: ¿por qué las dependencias se copian ANTES que el código?
- ¿Por qué el modelo NO va dentro de la imagen?

---

## Los 6 números del proyecto (memorízalos)

| Dato | Valor |
|---|---|
| Golden dataset | 40 casos, 9 ambiguos verificados a mano |
| Baseline (qwen2.5:7b, prompt v1, temp 0) | **87.5%** — easy 100 / medium 92.9 / hard 71.4 |
| Reproducibilidad | 3 runs idénticos → ruido = 0 |
| Demo de regresión (prompt v2 "optimizado") | global **+2.5 pts**… con **general −40** y 2 casos rotos |
| Resolución | 1 caso = 2.5 pts (por eso warning=3% ≈ "más de un caso") |
| Judge | 4.20/5 medio; latencia ~900 ms/caso |

## Historias para entrevista (elige 2-3)

1. **El churn:** "Mi sistema marcó CRITICAL un cambio que SUBÍA el accuracy 2.5 puntos,
   porque el desglose mostró una categoría hundida 40 puntos y 2 casos rotos. Un gate
   que mira solo el número global habría desplegado esa regresión."
2. **El versionado que miente:** "Cambié el contenido del prompt y olvidé subir la
   versión; el sistema reportó 'v1 → v1'. Lo arreglé versionando por hash de contenido
   con chequeo de inconsistencia — el mismo principio que ya usaba para el dataset."
3. **Ground truth como política:** "En los casos ambiguos, la etiqueta correcta no es
   un hecho, es una decisión de routing del producto. Por eso las etiquetas límite las
   decidí yo y quedaron documentadas en el campo notes."
4. **Ruido antes que umbrales:** "Antes de fijar umbrales verifiqué la reproducibilidad:
   tres runs idénticos a temperatura 0. Con ruido cero, cualquier delta es señal. En
   una API cloud habría tenido que medir la varianza primero."

## Lo que queda para ti (Fase 6)

- [ ] **Loom de ~3 min.** Guion sugerido: (1) "los equipos despliegan prompts a ciegas" +
  enseña el prompt v1 y el dataset (20s) · (2) `run` del baseline (30s) · (3) edita el
  prompt quitando las definiciones, `run` de nuevo (60s) · (4) el momento clave: señala
  el +2.5 global vs general −40 y el CRITICAL (40s) · (5) reporte HTML + workflow de CI
  bloqueando el merge (30s).
- [ ] Commit + repo público en GitHub (revisa que `.env` no exista en el historial).
- [ ] (Opcional, extensión 6.3) Minar logs reales de Bordados para ampliar el dataset.
