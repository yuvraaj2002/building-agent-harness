from enum import StrEnum


class ToolErrorCode(StrEnum):
    UNKNOWN_TOOL = "unknown_tool"
    INVALID_ARGUMENTS = "invalid_arguments"
    PATH_OUTSIDE_WORKSPACE = "path_outside_workspace"
    NOT_FOUND = "not_found"
    WRONG_PATH_TYPE = "wrong_path_type"
    PERMISSION_DENIED = "permission_denied"
    INVALID_ENCODING = "invalid_encoding"
    TIMEOUT = "timeout"
    IO_ERROR = "io_error"
    EXECUTION_FAILED = "execution_failed"
    BINARY_FILE = "binary_file"
    INVALID_REGEX = "invalid_regex"
    DEPENDENCY_MISSING = "dependency_missing"
    COMMAND_FAILED = "command_failed"
    NOT_GIT_REPOSITORY = "not_git_repository"
