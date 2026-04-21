import os
from dotenv import load_dotenv

load_dotenv()

HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8000"))
DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "novel.db")


def get_openai_api_key() -> str:
    return os.environ.get("OPENAI_API_KEY", "")


def get_openai_base_url() -> str:
    return os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")


def get_openai_model() -> str:
    return os.environ.get("OPENAI_MODEL", "gpt-4o")


# 保持向后兼容：模块级常量仍可用于启动时的初始读取
OPENAI_API_KEY = get_openai_api_key()
OPENAI_BASE_URL = get_openai_base_url()
OPENAI_MODEL = get_openai_model()
