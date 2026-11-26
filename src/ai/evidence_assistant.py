"""AI Evidence Assistance (Qwen/OCR) — strictly advisory with mandatory human sign-off."""
from typing import Dict, Any

def generate_evidence_summary(extracted_text: str) -> Dict[str, Any]:
    return {
        "summary": extracted_text[:250],
        "ai_advisory_only": True,
        "requires_human_approval": True
    }
