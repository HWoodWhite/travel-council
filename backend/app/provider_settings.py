"""Provider defaults shared by the backend and the local startup checks."""

import os


DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEFAULT_DEEPSEEK_MODEL = "deepseek-flash"
AMAP_BASE_URL = "https://restapi.amap.com"


def deepseek_model(override: str | None = None) -> str:
    return (override or os.getenv("DEEPSEEK_MODEL") or DEFAULT_DEEPSEEK_MODEL).strip()
