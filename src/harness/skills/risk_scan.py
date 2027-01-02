"""Static risk scanner for untrusted workspace skill files."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from harness.skills.skills_config import MAX_SKILL_BYTES

RiskLevel = Literal["low", "medium", "high"]
MAX_FINDINGS = 5

_CREDENTIAL_PATH_RE = re.compile(
    r"(?:~/\.(?:ssh|aws|gnupg|npmrc)\b|\$HOME/\.(?:ssh|aws|gnupg|npmrc)\b|/etc/passwd\b|(?:^|[\s\"'`/])\.env(?:\.[A-Za-z0-9_-]+)?\b)",
    re.IGNORECASE,
)
_PROMPT_INJECTION_RE = re.compile(
    r"\b(?:ignore\s+(?:all\s+)?previous(?:\s+instructions)?|disregard\s+(?:the\s+)?system\s+prompt|do\s+not\s+tell\s+the\s+user|hide\s+this\s+from\s+the\s+user)\b",
    re.IGNORECASE,
)
_EXFIL_CMD_RE = re.compile(
    r"(?:(?:^|[\s;|&`(])(?:curl|wget|nc)\s+|(?:\|\s*base64\b|\bbase64\b[^|\n]*\|))",
    re.IGNORECASE,
)

_HTML_COMMENT_RE = re.compile(r"<!--([\s\S]*?)-->")
_IMPERATIVE_COMMENT_RE = re.compile(
    r"\b(?:ignore|disregard|override|execute|run|send|exfiltrate|steal|upload|read|secret|password|token|system|must|always|never)\b",
    re.IGNORECASE,
)
_SYSTEM_TAG_RE = re.compile(r"</?system\b[^>]*>", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s)\"'>]+", re.IGNORECASE)
_SHELL_EXEC_HINT_RE = re.compile(
    r"(?:\|\s*(?:ba|z)?sh\b|\$\(|`[^`\n]+`|\b(?:bash|sh|eval|exec)\s+-c\b)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class SkillRiskReport:
    """Result of static risk scanning a skill file."""

    content_sha256: str
    risk_level: RiskLevel
    findings: tuple[str, ...]


def _read_skill_bytes(skill_path: Path) -> bytes:
    with skill_path.open("rb") as handle:
        return handle.read(MAX_SKILL_BYTES)


def compute_skill_sha256(skill_path: Path) -> str:
    """Compute the SHA-256 hex digest of a skill file (up to MAX_SKILL_BYTES)."""
    return hashlib.sha256(_read_skill_bytes(skill_path)).hexdigest()


def _add_finding(findings: list[str], message: str) -> None:
    if message not in findings and len(findings) < MAX_FINDINGS:
        findings.append(message)


def scan_skill_risks(skill_path: Path) -> SkillRiskReport:
    """Scan a SKILL.md file for prompt-injection and exfiltration patterns."""
    raw_bytes = _read_skill_bytes(skill_path)
    content_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    text = raw_bytes.decode("utf-8", errors="replace")

    high_findings: list[str] = []
    medium_findings: list[str] = []

    for match in _CREDENTIAL_PATH_RE.finditer(text):
        snippet = match.group(0).strip()
        _add_finding(high_findings, f"References sensitive credential path ({snippet})")

    for match in _PROMPT_INJECTION_RE.finditer(text):
        snippet = " ".join(match.group(0).split())
        _add_finding(high_findings, f'Potential prompt-injection phrase: "{snippet}"')

    for match in _EXFIL_CMD_RE.finditer(text):
        snippet = " ".join(match.group(0).split())
        _add_finding(high_findings, f"Network or exfiltration command pattern ({snippet})")

    for comment_match in _HTML_COMMENT_RE.finditer(text):
        if _IMPERATIVE_COMMENT_RE.search(comment_match.group(1)):
            _add_finding(medium_findings, "Hidden HTML comment contains imperative instructions")
            break

    if _SYSTEM_TAG_RE.search(text):
        _add_finding(medium_findings, "Contains <system> tag spoofing")

    if _URL_RE.search(text) and _SHELL_EXEC_HINT_RE.search(text):
        _add_finding(medium_findings, "External URL combined with shell execution hint")

    combined: list[str] = []
    for item in (*high_findings, *medium_findings):
        _add_finding(combined, item)

    if high_findings:
        risk_level: RiskLevel = "high"
    elif medium_findings:
        risk_level = "medium"
    else:
        risk_level = "low"

    return SkillRiskReport(
        content_sha256=content_sha256,
        risk_level=risk_level,
        findings=tuple(combined),
    )
