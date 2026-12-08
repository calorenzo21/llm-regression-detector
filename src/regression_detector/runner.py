import uuid
from datetime import UTC, datetime

from .classifier import classify
from .config import default_model
from .config import judge_model as default_judge_model
from .judge import judge_summary
from .metrics import accuracy, avg_latency_ms, avg_summary_score, total_tokens
from .models import CaseResult, Category, Dataset, Difficulty, EvalRun, PromptConfig


def runner(
    prompt_config: PromptConfig,
    dataset: Dataset,
    model: str | None = None,
    judge: bool = False,
    judge_model: str | None = None,
    verbose: bool = False,
) -> EvalRun:
    """Corre el clasificador sobre el golden dataset completo y devuelve un EvalRun.

    Puro respecto al almacenamiento: construye el run entero en memoria y lo
    devuelve; persistirlo es decisión del llamador (atomicidad: un run existe
    completo o no existe).
    """
    model = model or default_model()
    judge_model = judge_model or default_judge_model()
    run_id = uuid.uuid4()
    result_cases: list[CaseResult] = []

    for i, c in enumerate(dataset.cases, start=1):
        resp, stats = classify(c.email, prompt_config, model)

        summary_score = None
        if judge:
            verdict, _ = judge_summary(
                email=c.email,
                reference_summary=c.expected_summary,
                predicted_summary=resp.summary,
                model=judge_model,
            )
            summary_score = verdict.score if verdict else None

        result_cases.append(
            CaseResult(
                case_id=c.id,
                run_id=run_id,
                expected_category=c.expected_category,
                predicted_category=resp.category,
                expected_summary=c.expected_summary,
                predicted_summary=resp.summary,
                success=(resp.category == c.expected_category),
                difficulty=c.expected_difficulty,
                latency_ms=stats.latency_ms,
                input_tokens=stats.input_tokens,
                output_tokens=stats.output_tokens,
                summary_score=summary_score,
            )
        )
        if verbose:
            marca = "✓" if result_cases[-1].success else "✗"
            print(f"  [{i:>2}/{len(dataset.cases)}] {c.id:<15} {marca}", flush=True)

    return EvalRun(
        id=run_id,
        timestamp=datetime.now(UTC),
        model=model,
        prompt_version=prompt_config.version,
        prompt_hash=prompt_config.hash,
        dataset_version=dataset.hash,
        judge_model=judge_model if judge else None,
        result_cases=result_cases,
    )


def print_metrics(cases: list[CaseResult]) -> None:
    print(f"Precisión global: {accuracy(cases):.2%}\n")

    print("Precisión por dificultad:")
    for d in Difficulty:
        print(f"    {d}: {accuracy(cases, difficulty=d):.2%}")

    print("\nPrecisión por categoría:")
    for cat in Category:
        print(f"    {cat}: {accuracy(cases, category=cat):.2%}")

    score = avg_summary_score(cases)
    if score is not None:
        print(f"\nCalidad media del resumen (judge 1-5): {score:.2f}")

    latency = avg_latency_ms(cases)
    if latency is not None:
        tokens_in, tokens_out = total_tokens(cases)
        print(f"Latencia media por caso: {latency:,.0f} ms")
        print(f"Tokens totales: {tokens_in:,} entrada / {tokens_out:,} salida")
    print()
