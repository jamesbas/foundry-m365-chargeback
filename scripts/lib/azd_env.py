"""Read settings from the azd environment (`azd env get-values`).

Scripts never hard-code a subscription, resource group or tenant; they read the azd
environment written by `azd provision` (BUILD-SPEC 5.1 and Appendix A).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Iterable


class AzdEnvError(RuntimeError):
    """The azd environment couldn't be read or is missing values."""


def get_azd_env(environment: str | None = None) -> dict[str, str]:
    """Return the values of the selected (or named) azd environment."""
    azd = shutil.which("azd")
    if azd is None:
        raise AzdEnvError("azd isn't installed or isn't on PATH.")
    args = [azd, "env", "get-values", "--output", "json"]
    if environment:
        args += ["--environment", environment]
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise AzdEnvError(
            "Couldn't read the azd environment. Run 'azd env select <name>' or "
            f"'azd env refresh' first.\n{result.stderr.strip()}"
        )
    values: dict[str, str] = json.loads(result.stdout or "{}")
    return values


def require(values: dict[str, str], keys: Iterable[str]) -> dict[str, str]:
    """Return the requested keys, or raise if any is missing or empty."""
    missing = [k for k in keys if not values.get(k)]
    if missing:
        raise AzdEnvError(
            f"Missing azd environment values: {', '.join(missing)}. "
            "Run 'azd provision' (or 'azd env refresh') first."
        )
    return {k: values[k] for k in keys}
