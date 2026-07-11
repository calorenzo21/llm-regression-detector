# PLAN — Proyecto 1: Model Regression Detection System

> Pipeline estilo CI/CD que testea una feature LLM contra un golden dataset cada vez que cambia un prompt o modelo, detecta regresiones de calidad y alerta por Slack antes de que las salidas malas lleguen a usuarios.
>
> **Por qué este proyecto consigue entrevistas:** todos los equipos de IA despliegan cambios de prompt a ciegas. Este proyecto demuestra que pienso en lo que pasa *después* del deploy — la mentalidad que los hiring managers buscan y casi ningún candidato demuestra.
>
> **Narrativa de entrevista:** "Primero evaluaba a mano mi agente de producción (`/eval-diario` en Bordados), luego construí el sistema que lo automatiza." Y al hablar del proyecto, **liderar con cómo construí el golden dataset**: sembrado con datos etiquetados a mano y expandido con casos de fallo reales — la calidad de la evaluación está acotada por la calidad de los datos.

## Estado

- **Fase actual:** 3 — Motor de evaluación
- **Sesión en curso:** 3.2b (persistir los resultados por run → prerrequisito del diffing)
- **Última sesión completada:** 3.2a (resultados por caso + métricas por dificultad/categoría) — 2026-07-09
- 📊 **Baseline** (qwen2.5:7b · prompt v1 · temp=0): **87.5%** (35/40) — easy 100% · medium 92.86% · hard 71.43% | billing 100% · general 100% · technical 83.33% · account 75%
- 🔬 **Determinismo verificado:** 3 runs idénticos con la misma config → **suelo de ruido = 0**. Cualquier delta futuro es señal real, no azar. (Antes de `temperature=0` daba 85% — ese fue, sin querer, el primer cambio detectado por el propio sistema.)
- ⚠️ Ojo: el determinismo es propiedad del setup **local**. Las APIs cloud no lo garantizan ni a temp 0 → repetir el experimento si se migra.
- 📐 Resolución de la métrica: con 40 casos, **1 caso = 2.5%**. Umbrales de la guía ⇒ warning >3% ≈ "más de 1 caso roto"; crítico >8% ≈ "más de 3 casos rotos".
- ⏳ Pendiente menor: `general` quedó en 5 casos; ampliar cuando surja (el dataset crece con casos de fallo reales).
- **Enfoque de arquitectura:** empezamos **plano** y refactorizamos a puertos/adaptadores (hexagonal) cuando aparezca el dolor del acoplamiento. Ver D3 y la sección "Hoja de ruta de refactor" abajo.

## Cómo trabajamos este plan

- Avanzamos sesión a sesión, en orden. Cada sesión es pequeña (1–3 h) y termina con algo funcionando y **entendido**.
- Antes de escribir código de una sesión, repasamos los **conceptos** marcados; si hace falta, práctica aparte en `practicas/`.
- Las **decisiones** las tomo yo (son material de entrevista); el asistente me ayuda a razonarlas.
- Al cerrar cada sesión: marcar el checkbox, actualizar la sección Estado, y anotar en el registro de decisiones si hubo alguna.

## Stack (con el porqué de cada elección)

| Componente | Herramienta | Por qué |
|---|---|---|
| Lenguaje | Python 3.11+ | Estándar de la industria para tooling ML |
| Gestión de deps | **uv** (`pyproject.toml` + `uv.lock`) | Resuelve versiones compatibles y bloquea builds reproducibles; reemplaza pip+venv+requirements (D5) |
| LLM | **Ollama** (modelos locales, ej. `qwen2.5:7b`) | Local, sin coste ni API key, privado; y hace *real* el desacople de proveedor (D4) |
| Evals | Custom + RAGAS o DeepEval | Demuestra entender evaluación más allá de accuracy |
| Storage | SQLite + JSON | Cero infraestructura, portable, git-friendly |
| Alertas | Slack webhooks | Lo que usan los equipos reales |
| Scheduling | GitHub Actions | Corre en cada PR; el free tier alcanza |
| Visualización | Reporte HTML (o Streamlit) | Dashboard rápido para ver diffs |
| Contenedores | Docker | Production readiness |

## Decisiones iniciales

- [x] **D1 — Feature bajo test:** clasificador de emails de soporte (la propuesta de la guía). Los datos reales de Bordados quedan para la extensión opcional 6.3. *(2026-07-06, ver registro)*
- [x] **D2 — Repo:** `git init` desde la sesión 1.1; repo independiente para publicar por separado.

---

## Fase 1 — Feature bajo test *(guía: días 1–2)*

*Objetivo: tener la cosa que vamos a evaluar, con prompts versionados y salida tipada.*

- [x] **1.1** Estructura del repo + entorno (venv, dependencias, `.env`, `.gitignore`, git init). *(2026-07-06)*
- [x] **1.2** Prompts versionados en YAML (`/prompts`) + contrato `PromptConfig`/`Example` con Pydantic (`models.py`) + función `load_prompt` (`loader.py`) que lee y valida el YAML. *(2026-07-08)*
  - Conceptos vistos: YAML (bloques, listas de objetos, `\|` multilínea); Pydantic valida tipos en runtime (un `@dataclass` no); `**` desempaqueta dict→kwargs; import relativo `.` vs absoluto; `with` para cerrar recursos; nombrar por responsabilidad (`models.py` vs `loader.py`).
- [x] **1.3** La feature: `classifier(email, prompt)` en `classifier.py` — construye mensajes (system + few-shots como pares user/assistant en JSON + email), llama a Ollama con `format=ClassifierOutput.model_json_schema()`, parsea con `model_validate_json`. Salida `ClassifierOutput` (categoría restringida por enum + resumen). *(2026-07-08)*
  - Conceptos vistos: salida estructurada guiada por schema; roles system/user/assistant; few-shots como turnos de ejemplo; **"corre ≠ correcto"** (el bug silencioso del email hardcodeado).
  - ⚠️ **Pendiente para Fase 3 (crítico para regresiones):** fijar **temperatura=0 / seed** para que el modelo sea determinista — si no, el mismo email da respuestas distintas entre runs y no podrás distinguir una regresión real del ruido aleatorio. También: manejo de errores de parseo (por ahora fail-loud).

## Fase 2 — Golden dataset *(guía: días 2–4)*

*Objetivo: 50–100 casos escritos **a mano** (NO generados por LLM — el punto es que sean ground truth verificado por humanos).*

- [x] **2.1** Modelo `DatasetCase` (`id`, `email`, `expected_category: Category`, `expected_summary`, `expected_difficulty: Difficulty`, `notes`) + enum `Difficulty`. Formato de almacenamiento decidido: **JSONL versionado** (ver D6). *(2026-07-08)*
  - Conceptos vistos: golden = ground truth (input + salida esperada + metadata), NO contiene salida del modelo ni puntajes; el % de relevancia es un resultado de eval (Fase 3), no un campo del caso; JSONL da diffs limpios (1 caso = 1 línea).
- [x] **2.2** Generación de candidatos vía **workflow de 14 agentes Opus en paralelo** (uno por celda categoría×dificultad + edge cases: ambiguos, cortos, con typos, idiomas mezclados, sarcásticos) → 40 candidatos con etiquetas propuestas → `data/golden_dataset.jsonl`. *(2026-07-09)*
  - Pivote sobre D7: en vez de construir una herramienta reusable con qwen, generé de una vez con Opus (mejor diversidad) y el humano revisó solo el subconjunto ambiguo. Espíritu HITL intacto: LLM propone, humano dispone.
- [x] **2.3** Revisión humana de los **9 casos ambiguos**: decididos por "intención principal" (misma regla del system prompt). Cambios: `billing-008→account`, `account-008→technical`; los otros 7 confirmados. Notas de los ambiguos convertidas en documentación de la verificación humana. *(2026-07-09)*
  - Concepto vivido: en casos límite la etiqueta es una **decisión de política del producto**, no un hecho recuperable — por eso ni Opus puede decidirla por el dueño del dataset.

## Fase 3 — Motor de evaluación *(guía: días 4–7)*

- [x] **3.1** Runner (`runner.py`): toma un `PromptConfig` + golden dataset, corre cada caso, compara categoría → `RunnerResponse` (aciertos, fallos, accuracy, lista de fallos) + método `output()`. Clasificador con `temperature=0` (determinista). Baseline: **85%** (34/40). *(2026-07-09)*
  - Nota: runner **síncrono** por ahora — para 40 llamadas locales alcanza. Async (reintentos/rate limit) queda como optimización si el dataset crece (YAGNI).
  - Bugs cazados en review: args posicionales en Pydantic (van con nombre); `success` sumaba en cada iteración → accuracy siempre 1.0 ("corre ≠ correcto"); `Decimal(float)` captura la imprecisión del float.
- [x] **3.2a** `CaseResult` por **cada** caso (id, esperada, predicha, acierto, dificultad) + `print_metrics`: accuracy global, por dificultad y por categoría. *(2026-07-09)*
  - Bugs cazados: al calcular accuracy por estrato hay que dividir por el **subconjunto**, no por el total; **shadowing** de variable de bucle (`for c in Category` pisada por `for c in cases`); formatear con `:.2f` / `:.2%` **al mostrar** (nunca redondear el valor guardado — se necesita precisión para el diff).
  - Hallazgo: el gradiente por dificultad (100% → 92.86% → 71.43%) es **monótono** → los datos **validan las etiquetas de dificultad** del dataset.
- [ ] **3.2b** Persistir cada run (SQLite): metadata del run (timestamp, **modelo**, **versión de prompt**) + resultados por caso. Sin esto no hay diffing (3.5) ni atribución de causa (¿fue el prompt o el modelo?).
- [ ] **3.3** Scoring dimensión 2: relevancia del resumen con LLM-as-judge (escala 1–5).
  - Conceptos: diseño de rúbricas, sesgos del judge (posición, verbosidad), ¿judge del mismo modelo o distinto?
  - Práctica sugerida: escribir la rúbrica yo y probarla contra 5 casos donde ya sé la nota.
- [ ] **3.4** Dimensiones 3–4: latencia por request y uso de tokens.
- [ ] **3.5** Lógica de comparación (el valor central del sistema): diff contra el run anterior — delta de pass rate global, delta de accuracy por categoría, lista de casos que pasaron de pass→fail (regresiones) y de fail→pass (mejoras).
- [ ] **3.6** Significancia: ¿2 casos de 80 que cambian es señal o ruido? Umbrales configurables: warning si el delta supera 3%, crítico si supera 8%.
  - Conceptos: varianza entre runs del mismo prompt; por qué umbrales relativos.

## Fase 4 — Alertas y reportes *(guía: días 7–9)*

- [ ] **4.1** Reporte HTML de diff: metadata del run (versión de prompt, modelo, timestamp), scorecard vs. baseline, tabla de casos regresados con salida vieja vs. nueva **lado a lado**, y gráfico de tendencia de los últimos N runs.
- [ ] **4.2** Slack (incoming webhook): mensaje estructurado con estado pass/warn/fail, números titulares ("3 regresiones, accuracy 94%→89%") y link al reporte HTML.
- [ ] **4.3** Detección de "slow drift": media móvil de 7 runs; si cae bajo umbral aunque ningún run individual disparara alerta, warning de deriva lenta.
  - Conceptos: regresión brusca vs. deriva gradual — por qué el diff run-a-run no detecta la segunda. *(Decisión de diseño de la que estar orgulloso en la entrevista.)*

## Fase 5 — CI/CD *(guía: días 9–11)*

- [ ] **5.1** GitHub Action: trigger en cada PR que modifique `/prompts`; corre la eval, genera el reporte, comenta el PR con pass/fail, **bloquea el merge** si hay regresión crítica.
  - Conceptos: anatomía de un workflow, secrets, status checks requeridos.
- [ ] **5.2** Dockerfile que empaqueta runner + dataset + reporting; configuración por variables de entorno (API key, Slack webhook, umbrales).
- [ ] **5.3** README estilo documentación interna (onboarding de un compañero nuevo, NO tutorial): qué hace, setup, cómo añadir casos al dataset, cómo ajustar umbrales, decisiones de arquitectura con su porqué.

## Fase 6 — Pulido para portfolio *(guía: días 11–12)*

- [ ] **6.1** Loom de 3 min end-to-end: cambio un prompt → PR → eval → alerta Slack → reporte de diff.
- [ ] **6.2** Post corto (o sección del README): el problema (equipos despliegan a ciegas), el enfoque (CI/CD para comportamiento de modelos), y una decisión de diseño concreta (ej. por qué el slow drift se trackea aparte de las regresiones por run).
- [ ] **6.3** (Opcional, extensión guía #13) Minar logs reales de Bordados para expandir el golden dataset: clustering (HDBSCAN), auto-etiquetado con revisión humana, deduplicación. Diferenciador: datos de producción reales.

---

## Definición de terminado

- [ ] Un cambio de prompt malo abre un PR y el sistema lo bloquea con evidencia.
- [ ] Demo grabada ~3 min.
- [ ] README con narrativa y números ("detecta regresiones de X% con N casos golden").
- [ ] Puedo explicar cada decisión de arquitectura sin mirar el código.

## Hoja de ruta de refactor (plano → hexagonal)

Empezamos plano a propósito, para *sentir* por qué existe cada patrón antes de aplicarlo. En cada punto de dolor, el refactor lo hago **yo** (el usuario), guiado. Puntos previstos:

| # | Dolor que lo dispara | Refactor que aprendo |
|---|---|---|
| R1 | Al añadir el LLM-as-judge (3.3), vuelvo a escribir la llamada a OpenAI → duplicación | Extraer un puerto `LLMClient` + adaptador OpenAI (inversión de dependencias) |
| R2 | Quiero testear el runner sin gastar en la API real | Inyectar un `FakeLLM` que cumple el mismo contrato (inyección de dependencias) |
| R3 | La lógica de diff/umbrales está mezclada con SQLite | Aislar el `domain` (reglas puras) del storage (repository pattern) |
| R4 | Añadir Slack (4.2) mete detalles de red en la lógica de alerta | Puerto `Notifier` + adaptadores Slack/Console |

## Registro de decisiones

| Fecha | Decisión | Por qué |
|---|---|---|
| 2026-07-06 | D1: feature bajo test = clasificador de emails de la guía | El foco del proyecto es el *sistema de evaluación*, no la feature; el clasificador es limpio y universal. Lo personal (datos de Bordados) entra en la extensión 6.3 sin acoplar el repo a código privado. |
| 2026-07-06 | D2: repo git independiente desde el día 1 | Cada proyecto se publica por separado en GitHub; el historial de commits también cuenta la historia del build. |
| 2026-07-08 | D3: empezar plano y refactorizar a hexagonal cuando aparezca el dolor | El objetivo es *aprender a identificar* acoplamiento y puntos de refactor en cualquier codebase, no memorizar el patrón. Sentir el dolor antes de aplicar la solución fija la intuición. |
| 2026-07-08 | D4: usar Ollama (modelos locales) en vez de OpenAI | Sin coste ni API key, privado, y demuestra saber correr modelos locales. Trade-off: OpenAI es más "reconocible" en un CV, pero el desacople de proveedor (puerto `LLMClient`, R1) hace que se pueda soportar ambos. Pendiente para Fase 5/CI: cómo proveer Ollama en Docker/GitHub Actions. |
| 2026-07-08 | D5: migrar a `uv` como gestor de dependencias | Automatiza la resolución de versiones compatibles y genera `uv.lock` (builds reproducibles). Bajo coste (un binario), alto valor en los 3 proyectos. Reemplaza `requirements.txt` + venv manual. Cliente LLM: `ollama` directo (no LangChain en P1, se reserva para P3). |
| 2026-07-08 | D6: golden dataset en JSONL versionado; SQLite se reserva para los resultados de eval (Fase 3) | El dataset es un artefacto escrito a mano y versionado que se revisa en PRs → necesita diffs limpios (JSONL: 1 caso = 1 línea, robusto a errores por registro, estándar en ML). Los resultados son datos generados que se consultan/comparan → eso sí es trabajo de base de datos. |
| 2026-07-09 | D7: construir el dataset con un pipeline HITL (LLM redacta candidatos, humano etiqueta/cura) en vez de teclear 50-100 casos a mano | Teclear casos es data-entry sin valor pedagógico; el pipeline de curación es habilidad de IA-eng real (y el diferenciador de la guía #13). Regla innegociable: el LLM propone el *email*, pero las *etiquetas* (ground truth) las valida el humano — si no, la evaluación es circular (mediría si el modelo concuerda consigo mismo, no si acierta). |
