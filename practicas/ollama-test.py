
from ollama import chat

response = chat(
    model='qwen2.5:7b', 
    messages=[
        {
            "role": "system",
            "content": "Eres un agente clasificador de correos.No des detalles ni instrucciones que no se te dan"
        },
        {
            "role": "user",
            "content": "Hola quien eres?"
        }
    ])
print(response.message.content)