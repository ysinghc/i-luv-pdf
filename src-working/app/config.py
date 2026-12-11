import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = Path(os.getenv("PDF_AI_DATA_DIR", BASE_DIR / ".data" / "sessions"))
FASTEMBED_CACHE_DIR = Path(os.getenv("FASTEMBED_CACHE_DIR", BASE_DIR / ".data" / "fastembed_cache"))
EMBED_MODEL_NAME = os.getenv("EMBED_MODEL_NAME", "BAAI/bge-small-en-v1.5")
STATIC_DIR = BASE_DIR / "static"
FRONTEND_DIST_DIR = BASE_DIR / "frontend" / "dist"

LLM_BASE_URL = os.getenv(
    "LLM_BASE_URL",
    "https://unoq-node-01.tarpan-scylla.ts.net/v1/chat/completions",
)
LLM_API_KEY = os.getenv(
    "LLM_API_KEY",
    "d5c7f182a94beec5dd78cc00e01ac4200707393ef4012933",
)
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3.5-2b")
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "90"))
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8080"))

DATA_DIR.mkdir(parents=True, exist_ok=True)
