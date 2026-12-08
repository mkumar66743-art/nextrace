"""SMS text. Every incident alert carries status, area and city, crime type, severity,
description, date and time, and precautions."""

HEADLINE = {
    "RED": "🚨 HIGH CRIME ALERT!",
    "YELLOW": "⚠️ CAUTION!",
    "GREEN": "✅ GREEN ALERT!",
}

PRECAUTIONS = {
    "RED": "Avoid the affected location if possible. Stay in busy, well-lit places and keep your phone charged. Dial 112 in an emergency.",
    "YELLOW": "Stay alert, keep valuables out of sight and use trusted transport. Dial 112 in an emergency.",
    "GREEN": "Keep your normal safety habits. Dial 112 in an emergency.",
}

MAX_DESCRIPTION = 280


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= MAX_DESCRIPTION else text[: MAX_DESCRIPTION - 1].rstrip() + "…"


def incident_message(*, band: str, area: str, city: str, crime_type: str, severity: str, description: str,
                     when_ist: str) -> str:
    place = f"{area}, {city}"
    if band == "RED":
        lead = f"A high-risk crime incident has been reported in {place}."
    elif band == "YELLOW":
        lead = f"A verified incident was reported in {place}. {city} has a moderate crime risk."
    else:
        lead = f"A verified incident was reported in {place}. {city} has a low crime risk on NCRB 2024 data."
    return (
        f"{HEADLINE[band]} {lead} Crime Type: {crime_type}. Severity: {severity}. "
        f"Details: {_short(description)} Date: {when_ist} IST. "
        f"Precautions: {PRECAUTIONS[band]} Alert status: {band}."
    )


def band_change_message(*, city: str, band: str, rate: float) -> str:
    return (
        f"{HEADLINE[band]} Risk level update for {city}: now {band} "
        f"({rate:,.0f} reported cases per lakh residents, NCRB 2024). "
        f"Precautions: {PRECAUTIONS[band]} Alert status: {band}."
    )


def code_message(code: str) -> str:
    return f"NexTrace code: {code}. It expires in 10 minutes. Never share it."
