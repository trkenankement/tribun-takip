"""Write optional CI metadata only to the runner's own command files."""

import os
import re
from pathlib import Path

_PREFIXES = {"GITHUB_OUTPUT": "set_output_", "GITHUB_STEP_SUMMARY": "step_summary_"}


def command_file(variable: str) -> Path | None:
    prefix = _PREFIXES[variable]
    value = os.environ.get(variable)
    if not value:
        return None
    runner_temp = os.environ.get("RUNNER_TEMP")
    if not runner_temp:
        raise ValueError("CI command file requires RUNNER_TEMP")
    directory = (Path(runner_temp) / "_runner_file_commands").resolve(strict=True)
    candidate = Path(value)
    if not candidate.is_absolute() or candidate.is_symlink():
        raise ValueError("Invalid CI command file")
    resolved = candidate.resolve(strict=True)
    if resolved.parent != directory or not re.fullmatch(prefix + r"[0-9a-fA-F-]+", resolved.name) or not resolved.is_file():
        raise ValueError("Invalid CI command file")
    return resolved
