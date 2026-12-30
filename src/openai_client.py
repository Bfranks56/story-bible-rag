"""Create the OpenAI client only when an operation needs it."""

import os
from functools import lru_cache

from dotenv import load_dotenv
from openai import OpenAI


@lru_cache(maxsize=1)
def get_openai_client():
    load_dotenv()
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "OPENAI_API_KEY is required for OpenAI operations; set it in the environment or .env file."
        )
    return OpenAI(api_key=api_key)
