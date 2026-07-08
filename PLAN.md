# PLAN — Proyecto 1: Model Regression Detection System

> Pipeline estilo CI/CD que testea una feature LLM contra un golden dataset cada vez que cambia un prompt o modelo, detecta regresiones de calidad y alerta por Slack antes de que las salidas malas lleguen a usuarios.
>
> **Por qué este proyecto consigue entrevistas:** todos los equipos de IA despliegan cambios de prompt a ciegas. Este proyecto demuestra que pienso en lo que pasa *después* del deploy — la mentalidad que los hiring managers buscan y casi ningún candidato demuestra.
>
> **Narrativa de entrevista:** "Primero evaluaba a mano mi agente de producción (`/eval-diario` en Bordados), luego construí el sistema que lo automatiza." Y al hablar del proyecto, **liderar con cómo construí el golden dataset**: sembrado con datos etiquetados a mano y expandido con casos de fallo reales — la calidad de la evaluación está acotada por la calidad de los datos.

## Estado

- **Fase actual:** 2 — Golden dataset
- **Sesión en curso:** 2.1 (esquema de un caso de test)
- **Última sesión completada:** 1.3 (clasificador con Ollama + salida estructurada) — 2026-07-08 → **✅ Fase 1 COMPLETA**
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

- [ ] **2.1** Esquema de un caso: ID estable, input, salida esperada, `expected_difficulty`, campo `notes` explicando por qué el caso importa. Dataset como JSON versionado (para rastrear cuándo cambia el listón).
  - Conceptos: ¿qué hace "golden" a un dataset? ¿Por qué a mano y no con un LLM?
- [ ] **2.2** Primeros 25 casos (los claros de cada categoría) + 10 edge cases deliberados: emails ambiguos entre dos categorías, extremadamente cortos, con typos, en idiomas mezclados, sarcásticos.
- [ ] **2.3** Completar hasta 50–100. Revisar cobertura por categoría y dificultad.
  - Práctica sugerida: clasificar 10 casos yo mismo antes de ver qué dice el modelo — calibra mi intuición de qué es "difícil".

## Fase 3 — Motor de evaluación *(guía: días 4–7)*

- [ ] **3.1** Test runner: toma un `PromptConfig` + golden dataset, corre cada caso, recolecta salidas crudas. Async batching para coste y velocidad.
  - Conceptos: asyncio básico, por qué async para llamadas a APIs, rate limits.
- [ ] **3.2** Scoring dimensión 1: match exacto de categoría (binario). Persistir todas las dimensiones por caso (SQLite + JSON).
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
