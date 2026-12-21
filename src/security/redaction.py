"""Field-level redaction shared by API logs and the JSON log formatter."""

REDACTED_KEYS = {
    "authorization",
    "password",
    "secret",
    "token",
    "client_secret",
    "ssn",
    "pan",
    "aadhaar",
    "document",
    "file",
    "content",
    "ocr_text",
}


def sanitize_fields(data: dict) -> dict:
    cleaned: dict = {}
    for key, value in data.items():
        normalized_key = key.lower().replace("-", "_")
        if normalized_key in REDACTED_KEYS or any(
            marker in normalized_key
            for marker in ("password", "secret", "token", "authorization", "aadhaar", "pan")
        ):
            cleaned[key] = "[REDACTED]"
        elif isinstance(value, dict):
            cleaned[key] = sanitize_fields(value)
        elif isinstance(value, list):
            cleaned[key] = [
                sanitize_fields(item) if isinstance(item, dict) else item
                for item in value
            ]
        else:
            cleaned[key] = value
    return cleaned
