# Configuration - will be obfuscated
import os
from pathlib import Path


class Config:
    """Application Configuration"""

    # Database
    DATABASE_URL = os.getenv(
        "DATABASE_URL", "postgresql://user:password@localhost:5432/loan_audit"
    )

    # YOLO Model
    YOLO_MODEL_PATH = os.path.join(
        Path(__file__).parent.parent, "models", "yolov8_loan_docs.pt"
    )
    YOLO_CONFIDENCE = 0.75

    # Keycloak Auth
    KEYCLOAK_SERVER_URL = os.getenv("KEYCLOAK_URL", "http://localhost:8080")
    KEYCLOAK_REALM = "home-loan-audit"
    KEYCLOAK_CLIENT_ID = "loan-audit-client"
    KEYCLOAK_CLIENT_SECRET = os.getenv("KEYCLOAK_SECRET", "your-secret-key")

    # Flask API
    FLASK_PORT = int(os.getenv("FLASK_PORT", 5000))
    FLASK_DEBUG = os.getenv("FLASK_DEBUG", False)

    # Streamlit Frontend
    STREAMLIT_PORT = int(os.getenv("STREAMLIT_PORT", 8501))

    # SMS Service
    SMS_API_KEY = os.getenv("SMS_API_KEY", "")
    SMS_PROVIDER = os.getenv("SMS_PROVIDER", "twilio")

    # Security
    SECRET_KEY = os.getenv("SECRET_KEY", "change-me-in-production")
    JWT_SECRET = os.getenv("JWT_SECRET", "jwt-change-me-in-production")
