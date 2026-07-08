from regression_detector.classifier import classifier
from regression_detector.loader import load_prompt

prompt = load_prompt('prompts/classifier_v1.yaml')
email = 'No se me ha hecho el reembolso programado para hoy que puede estar pasando????'

response = classifier(email, prompt)
print(f'Categoria: {response.category} Resumen: {response.summary}')