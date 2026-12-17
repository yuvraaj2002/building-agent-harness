from enum import StrEnum


class ProviderKeyState(StrEnum):
    CONFIGURED = "configured"
    NOT_CONFIGURED = "not_configured"
    UNAVAILABLE = "unavailable"
