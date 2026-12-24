"""6A step 1: check the key and model id work. One question, one answer.

    python agent/hello_llm.py
"""
import config
import llm

client = llm.make_client()
response = llm.generate(
    client,
    "In two short sentences: what is a timeout in a chain of microservices?",
    None,
)
usage = response.usage_metadata
print("MODEL:", config.MODEL)
print("ANSWER:", response.text)
print(f"TOKENS: prompt {usage.prompt_token_count}, answer {usage.candidates_token_count}, "
      f"thinking {usage.thoughts_token_count}")