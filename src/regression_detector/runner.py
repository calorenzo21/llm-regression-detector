from .classifier import classifier
from .models import DatasetCase, PromptConfig, CaseResult, Difficulty, Category
from decimal import Decimal

def print_metrics(cases: list[CaseResult]):
    # Global accuracy
    g_accuracy = sum(1 for c in cases if c.success) / len(cases)

    # Difficulty accuracy
    d_accuracy: dict[Difficulty, Decimal] = {}
    for d in Difficulty:
        count = 0
        success = 0
        for c in cases:
            if c.difficulty == d:
                count+=1
                if c.success:
                    success+=1
        d_accuracy[d] = (Decimal(success) / Decimal(count)) * 100

    # Category accuracy
    c_accuracy: dict[Category, Decimal] = {}
    for c in Category:
        count = 0
        success = 0
        for cs in cases:
            if cs.expected_category == c:
                count+=1
                if cs.success:
                    success+=1
        c_accuracy[c] = (Decimal(success) / Decimal(count)) * 100

    print(f'Precision global: {g_accuracy}\n')
    print("Precision por Dificultad:\n")
    for d in Difficulty:
        print(f'    {d}: {d_accuracy[d]:.2f}%')
    print("\nPrecision por Categoria:\n")
    for c in Category:
        print(f'    {c}: {c_accuracy[c]:.2f}%')
    print("\n")
    

def runner(prompt_config: PromptConfig, cases: list[DatasetCase]) -> list[CaseResult]:
    result_cases: list[CaseResult] = []
    for c in cases:
        resp = classifier(c.email, prompt_config)
        if resp.category != c.expected_category:
            result_cases.append(
                CaseResult(
                    id=c.id, 
                    expected_category=c.expected_category, 
                    predicted_category=resp.category, 
                    success=False, 
                    difficulty=c.expected_difficulty
                )
            )
        else:
            result_cases.append(
                CaseResult(
                    id=c.id, 
                    expected_category=c.expected_category, 
                    predicted_category=resp.category, 
                    success=True, 
                    difficulty=c.expected_difficulty
                )
            )
    return result_cases


