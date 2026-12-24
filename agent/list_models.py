"""List the models your key can use, so you can copy the model id.

    python agent/list_models.py
"""
import config
from google import genai

client = genai.Client(api_key=config.API_KEY)   # kept in a variable so it stays open while we read the list
for model in client.models.list():
    if "generateContent" in (model.supported_actions or []):
        print(model.name.replace("models/", ""), "|", model.display_name)