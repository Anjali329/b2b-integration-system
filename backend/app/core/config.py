"""
app/core/config.py
──────────────────
Application settings loaded from the .env file using pydantic-settings.

Key design decisions:
  • Strongly typed: Each setting has an explicit Python type checked at startup.
  • Environment variable parsing: Lists like ALLOWED_ORIGINS can be supplied
    as comma-separated strings in .env or as JSON arrays.
  • Security: Sensitive values (like SECRET_KEY and DATABASE_URL) are kept in .env, never hardcoded.
"""
from typing import List, Union
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Application Info
    APP_NAME: str = "EDI/XML Transaction Validator"
    APP_VERSION: str = "1.0.0"
    ENVIRONMENT: str = "development"  # development, staging, production
    DEBUG: bool = True

    # API Routing
    API_V1_STR: str = "/api/v1"

    # CORS: Allowed origins for frontend clients
    ALLOWED_ORIGINS: Union[List[str], str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    # Database Configuration
    # Defaults to PostgreSQL with psycopg2 driver
    DATABASE_URL: str = "postgresql+psycopg2://postgres:postgres@localhost:5432/b2b_validator"
    DATABASE_POOL_SIZE: int = 10
    DATABASE_MAX_OVERFLOW: int = 20
    DATABASE_ECHO: bool = False

    # Logging
    LOG_LEVEL: str = "INFO"

    # Security
    SECRET_KEY: str = "change_me_to_a_random_32_character_string_for_dev"

    # File Upload Configuration
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_SIZE_MB: int = 20
    ALLOWED_EXTENSIONS: Union[List[str], str] = [".xml", ".csv", ".json", ".edi", ".txt"]

    @field_validator("ALLOWED_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: Union[str, List[str]]) -> List[str]:
        """
        Parses ALLOWED_ORIGINS if provided as a comma-separated string in .env:
        e.g. ALLOWED_ORIGINS="http://localhost:5173,http://127.0.0.1:5173"
        """
        if isinstance(value, str):
            if not value.strip().startswith("["):
                return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("ALLOWED_EXTENSIONS", mode="before")
    @classmethod
    def parse_allowed_extensions(cls, value: Union[str, List[str]]) -> List[str]:
        """
        Parses ALLOWED_EXTENSIONS if provided as comma-separated string:
        e.g. ALLOWED_EXTENSIONS=".xml,.csv,.json,.edi,.txt"
        """
        if isinstance(value, str):
            if not value.strip().startswith("["):
                return [ext.strip().lower() for ext in value.split(",") if ext.strip()]
        elif isinstance(value, list):
            return [ext.strip().lower() for ext in value]
        return value

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


# Singleton instance used throughout the backend
settings = Settings()
