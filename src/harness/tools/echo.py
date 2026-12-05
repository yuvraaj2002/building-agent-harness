def echo(text: str = "") -> str:
    """Return the provided text with an ok prefix."""
    return f"ok: {text}"


ECHO_PARAMETERS: dict[str, object] = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "description": "Text to echo back."},
    },
    "required": ["text"],
}
