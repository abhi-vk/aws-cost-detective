"""Load KEY=VALUE lines from a local .env file into the environment.

For local runs only, so the LLM key doesn't have to be typed into every new
terminal. Standard library only (no python-dotenv dependency). Variables that
are already set win, so CI's GitHub secrets are never overridden. The .env
file is in .gitignore and .dockerignore: it never reaches the repo or the image.
"""

import os


def load(path: str = ".env") -> None:
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip().strip('"').strip("'")
            if value:  # an empty value means "not configured"
                os.environ.setdefault(key.strip(), value)
