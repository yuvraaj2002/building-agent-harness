class ToolError(ValueError):
    """An expected tool failure with a stable code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
