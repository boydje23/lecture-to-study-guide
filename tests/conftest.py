"""Test setup: dummy settings so app.py imports without real Azure keys.
Every Azure call is replaced with a fake in the tests, so CI never touches Azure."""
import os
import sys

os.environ.setdefault("AZURE_SPEECH_KEY", "test-key")
os.environ.setdefault("AZURE_SPEECH_REGION", "southcentralus")
os.environ.setdefault("AZURE_LANGUAGE_KEY", "test-key")
os.environ.setdefault("AZURE_LANGUAGE_ENDPOINT", "https://example.cognitiveservices.azure.com/")
os.environ["APPLICATIONINSIGHTS_CONNECTION_STRING"] = ""  # empty = telemetry off; load_dotenv will not override it
os.environ["COSMOS_ENDPOINT"] = ""  # empty = in-memory history, never the real Cosmos DB
os.environ["DEV_USER_ID"] = ""      # tests choose the user themselves
os.environ["FOUNDRY_ENDPOINT"] = ""  # empty = study-info stage off unless a test turns it on
for var in ("WEBSITE_AUTH_ENABLED", "WEBSITE_SITE_NAME"):
    os.environ.pop(var, None)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
