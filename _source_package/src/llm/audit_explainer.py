import os
import re
import requests
from dotenv import load_dotenv

load_dotenv()

OLLAMA_URL = os.getenv("OLLAMA_URL", "").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:14b")

TIMEOUT = 120


def clean_text(value, limit=3000):
    """Remove control characters and limit prompt size."""
    text = str(value or "")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    return text[:limit]


def build_prompt(finding):
    loan_id = clean_text(finding.get("loan_id", "Not supplied"), 100)
    rule_id = clean_text(finding.get("rule_id", "Not supplied"), 100)
    severity = clean_text(finding.get("severity", "Not supplied"), 50)
    category = clean_text(finding.get("category", "Not supplied"), 100)
    description = clean_text(
        finding.get("description", finding.get("finding", "")), 2000
    )

    return f"""
You are an audit assistance system for an Indian scheduled commercial
bank's retail home loan audit team.

Explain the supplied automated audit exception using only the information
provided below.

LOAN REFERENCE: {loan_id}
RULE REFERENCE: {rule_id}
SEVERITY: {severity}
CATEGORY: {category}
AUTOMATED EXCEPTION: {description}

Return your response using exactly these sections:

1. WHAT WAS DETECTED
Explain the exception in plain professional language.

2. WHY IT MATTERS
Explain the possible audit or control implication. Do not claim fraud,
regulatory breach or financial loss without supporting evidence.

3. EVIDENCE TO VERIFY
List the documents, records or approvals an auditor should inspect.

4. RECOMMENDED AUDIT ACTION
Suggest practical verification and follow-up steps.

5. LIMITATIONS
State what cannot be concluded from the supplied information.

Important:
- Do not invent facts, amounts, dates, policies or regulatory provisions.
- Do not assume the exception is a confirmed audit finding.
- Do not approve or reject the loan.
- Clearly distinguish detected facts from possible implications.
- If evidence is insufficient, say so.
- Keep the response concise and professional.
"""


def explain_finding(finding):
    if not OLLAMA_URL:
        return {
            "success": False,
            "error": "OLLAMA_URL is missing from the .env file.",
            "explanation": "",
        }

    prompt = build_prompt(finding)

    # Supports either an Ollama host URL or a full /api/generate URL.
    endpoint = (
        OLLAMA_URL
        if OLLAMA_URL.endswith("/api/generate")
        else f"{OLLAMA_URL}/api/generate"
    )

    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0.2,
        },
    }

    try:
        response = requests.post(
            endpoint,
            json=payload,
            timeout=TIMEOUT,
        )
        response.raise_for_status()

        data = response.json()
        explanation = data.get("response", "").strip()

        if not explanation:
            return {
                "success": False,
                "error": "The model returned an empty response.",
                "explanation": "",
            }

        return {
            "success": True,
            "error": None,
            "explanation": explanation,
            "model": OLLAMA_MODEL,
        }

    except requests.exceptions.Timeout:
        error = "The AI request timed out. Try again."
    except requests.exceptions.ConnectionError:
        error = "Could not connect to the configured Ollama endpoint."
    except requests.exceptions.HTTPError as exc:
        error = f"Ollama HTTP error: {exc}"
    except Exception as exc:
        error = f"AI explanation failed: {exc}"

    return {
        "success": False,
        "error": error,
        "explanation": "",
    }


if __name__ == "__main__":
    sample = {
        "loan_id": "HL003",
        "rule_id": "POST-001",
        "severity": "CRITICAL",
        "category": "Disbursement",
        "description": "Disbursed amount exceeds sanctioned amount.",
    }

    result = explain_finding(sample)

    if result["success"]:
        print(result["explanation"])
    else:
        print("ERROR:", result["error"])
