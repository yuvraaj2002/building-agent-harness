"""Provider failures that the runtime can handle without inspecting error text."""


class ContextLengthExceeded(RuntimeError):
    """The provider rejected a request because its active context is too large."""


def is_context_length_error(status_code: int, payload: object) -> bool:
    """Recognize explicit context rejections; never treat quota/rate errors as one."""
    if status_code not in {400, 413, 422} or not isinstance(payload, dict):
        return False
    error = payload.get("error", payload)
    if isinstance(error, str):
        codes, message = set(), error.lower()
    elif isinstance(error, dict):
        codes = {str(error.get(field) or "").lower() for field in ("code", "type")}
        message = str(error.get("message") or "").lower()
    else:
        return False
    if codes & {"context_length_exceeded", "context_window_exceeded", "max_context_length_exceeded", "prompt_too_long", "input_too_long"}:
        return True
    return any(fragment in message for fragment in (
        "maximum context length", "context length exceeded", "context window exceeded",
        "prompt is too long", "input exceeds the context", "exceeds the context window",
        "exceeds the context length",
    ))
