from regression_detector.loader import load_dataset, load_prompt
from regression_detector.runner import runner, print_metrics


prompt = load_prompt('prompts/classifier_v1.yaml')
dataset = load_dataset('data/golden_dataset.jsonl')

result_cases = runner(prompt, dataset)
print_metrics(result_cases)