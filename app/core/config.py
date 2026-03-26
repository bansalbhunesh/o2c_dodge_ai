from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "Business Graph API"
    VERSION: str = "0.1.0"
    ALLOWED_ORIGINS: List[str] = ["http://localhost:3000", "http://localhost:5173"]
    O2C_DATA_DIR: str = "data/sap-o2c-data"
    O2C_DATA_URL: str = ""
    INVOICE_CACHE_TTL_SECONDS: int = 60
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-1.5-flash"
    QUERY_RESULT_LIMIT: int = 50

    model_config = SettingsConfigDict(env_file=".env")


settings = Settings()
