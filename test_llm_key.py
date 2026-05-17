#!/usr/bin/env python
"""
Standalone LLM connectivity checker.
Run from the project root:
    python test_llm_key.py

Reads LLM_PROVIDER (and the matching key/model) from .env.
"""

import os
import sys

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

provider = os.environ.get("LLM_PROVIDER", "gemini").lower()
print(f"🔍  LLM_PROVIDER = {provider}\n")

if provider == "gemini":
    api_key = os.environ.get("GEMINI_API_KEY", "")
    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")

    if not api_key:
        print("❌  GEMINI_API_KEY is not set. Check your .env file.")
        sys.exit(1)

    print(f"🔑  Key: {api_key[:6]}...{api_key[-4:]}   Model: {model}")
    print("📡  Sending test request to Gemini...\n")

    try:
        from google import genai
        from google.genai import types
    except ImportError:
        print("❌  'google-genai' not installed. Run: pip install google-genai")
        sys.exit(1)

    client = genai.Client(api_key=api_key)
    try:
        response = client.models.generate_content(
            model=model,
            contents="Reply with exactly: OK",
        )
        print(f"✅  Gemini works! Reply: '{response.text.strip()}'")
        usage = response.usage_metadata
        print(f"    Tokens — prompt: {usage.prompt_token_count}, output: {usage.candidates_token_count}")
    except Exception as exc:
        print(f"❌  Gemini call failed:\n    {exc}")
        sys.exit(1)

elif provider == "ollama":
    base_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1")
    model = os.environ.get("OLLAMA_MODEL", "llama3.1")

    print(f"🖥️   Base URL: {base_url}   Model: {model}")
    print("📡  Sending test request to Ollama...\n")

    try:
        from openai import OpenAI
    except ImportError:
        print("❌  'openai' not installed. Run: pip install openai")
        sys.exit(1)

    client = OpenAI(api_key="ollama", base_url=base_url)
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "Reply with exactly: OK"}],
            max_tokens=10,
        )
        reply = response.choices[0].message.content.strip()
        print(f"✅  Ollama works! Reply: '{reply}'")
    except Exception as exc:
        print(f"❌  Ollama call failed:\n    {exc}")
        print("\nMake sure Ollama is running: ollama serve")
        print(f"And the model is pulled:     ollama pull {model}")
        sys.exit(1)

else:
    print(f"❌  Unknown LLM_PROVIDER: '{provider}'. Must be 'gemini' or 'ollama'.")
    sys.exit(1)
