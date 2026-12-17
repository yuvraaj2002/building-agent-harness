from enum import StrEnum


class ProviderKeySource(StrEnum):
    KEYRING = "keyring"
    ENVIRONMENT = "environment"
