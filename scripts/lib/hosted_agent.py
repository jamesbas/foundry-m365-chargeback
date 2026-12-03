"""Create a hosted agent version from agents/hosted-agent (BUILD-SPEC 7.2), as source code.

Called by scripts/20-deploy-hosted-agent.ps1:
    python scripts/lib/hosted_agent.py

Run from inside the VNet. Zips agents/hosted-agent/src and requirements.txt deterministically,
then creates a new version with the azure-ai-projects SDK (create_version_from_code) only when
the code, protocols, size, environment or description changed. It waits for the version to
become active, opens and closes a session on it to prove it can start (a version can report
active and still fail every session with agent_version_failed), and prints the agent name,
version and the agent identity's object ID (scripts/25-grant-agent-identity-telemetry.ps1
grants that identity Monitoring Metrics Publisher).

Source-code deployment instead of `azd deploy` or an image from the private registry; see
agents/hosted-agent/agent.yaml and infra/foundry/SOURCE.md.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import re
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.azd_env import get_azd_env, require
from lib.foundry import FoundryClient, default_credential, ensure_project_reachable

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
AGENT_DIR = REPO_ROOT / "agents" / "hosted-agent"
_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(:-([^}]*))?\}")
# The platform reserves these prefixes for the variables it injects.
RESERVED_PREFIXES = ("FOUNDRY_", "AGENT_")
RESERVED_NAMES = ("APPLICATIONINSIGHTS_CONNECTION_STRING",)
_FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)


def load_definition(agent_dir: Path = AGENT_DIR) -> dict[str, Any]:
    import yaml

    return yaml.safe_load((agent_dir / "agent.yaml").read_text(encoding="utf-8"))


def code_files(agent_dir: Path = AGENT_DIR) -> dict[str, bytes]:
    """Archive name -> content: src/**/*.py at the ZIP root, plus requirements.txt."""
    files = {
        path.relative_to(agent_dir / "src").as_posix(): path.read_bytes()
        for path in (agent_dir / "src").rglob("*.py")
        if "__pycache__" not in path.parts
    }
    files["requirements.txt"] = (agent_dir / "requirements.txt").read_bytes()
    return files


def build_code_zip(files: dict[str, bytes]) -> bytes:
    """Deterministic ZIP so unchanged code keeps its hash on any OS.

    Sorted names, a fixed timestamp, LF endings, and plain MS-DOS entries (create_system 0, no
    Unix mode bits) like a Windows-made ZIP: an archive with Unix mode bits and 1980
    timestamps failed the service's build with "No Python dependency manifest found at the
    project root" (M5).
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=_FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            # MS-DOS "archive" attribute; writestr would replace 0 with Unix 0o600 mode bits.
            info.external_attr = 0x20
            archive.writestr(info, files[name].replace(b"\r\n", b"\n"))
    return buffer.getvalue()


def resolve_env_refs(value: str, env: dict[str, str]) -> str:
    """Replace ${NAME} with the azd environment value; fail if it's missing or empty.

    ${NAME:-default} is optional: it uses the default (which can be empty) when NAME isn't set,
    for example ${MOCK_MCP_URL:-} when the mock tool (M11) is off.
    """

    def lookup(match: re.Match[str]) -> str:
        name = match.group(1)
        if env.get(name):
            return env[name]
        if match.group(2) is not None:
            return match.group(3)
        raise SystemExit(
            f"agent.yaml references ${{{name}}}, which isn't set in the azd environment."
        )

    return _ENV_REF.sub(lookup, value)


def build_definition(
    spec: dict[str, Any], env: dict[str, str], content_hash: str
) -> dict[str, Any]:
    """HostedAgentDefinition fields (without `kind`) for a source-code version."""
    variables = {
        name: resolve_env_refs(str(value), env)
        for name, value in (spec.get("env") or {}).items()
    }
    reserved = [
        n for n in variables if n.startswith(RESERVED_PREFIXES) or n in RESERVED_NAMES
    ]
    if reserved:
        raise SystemExit(
            f"agent.yaml sets platform-reserved variables: {', '.join(reserved)}."
        )
    resources = (spec.get("container") or {}).get("resources") or {}
    code = spec["codeConfiguration"]
    return {
        "cpu": str(resources["cpu"]),
        "memory": str(resources["memory"]),
        "environment_variables": variables,
        "protocol_versions": [
            {"protocol": str(p["protocol"]), "version": str(p["version"])}
            for p in spec["protocols"]
        ],
        "code_configuration": {
            "runtime": str(code["runtime"]),
            "entry_point": [str(part) for part in code["entryPoint"]],
            "dependency_resolution": str(
                code.get("dependencyResolution", "remote_build")
            ),
            "content_hash": content_hash,
        },
    }


def definition_matches(current: dict[str, Any] | None, desired: dict[str, Any]) -> bool:
    """True when the latest version's definition already equals the desired one."""
    if not current or current.get("kind") != "hosted":
        return False
    return all(current.get(key) == value for key, value in desired.items())


def version_status(details: Any) -> str:
    """Lower-case status ("active", "creating", ...) from an AgentVersionDetails.

    The SDK returns an enum whose str() is "AgentVersionStatus.ACTIVE", so read its value.
    """
    status = getattr(details, "status", None)
    return str(getattr(status, "value", status) or "").lower()


def _wait_until_active(project: Any, name: str, version: str, timeout: int) -> None:
    deadline = time.monotonic() + timeout
    while True:
        status = version_status(
            project.agents.get_version(agent_name=name, agent_version=version)
        )
        if status == "active":
            return
        if status == "failed":
            raise SystemExit(f"{name} version {version} failed to build or start.")
        if time.monotonic() > deadline:
            raise SystemExit(
                f"{name} version {version} is still {status or 'starting'} after {timeout} seconds."
            )
        time.sleep(10)


def _check_session_starts(project: Any, name: str, version: str) -> None:
    """Open and close a session on the version: the only check that it can actually run."""
    from azure.ai.projects.models import VersionRefIndicator
    from azure.core.exceptions import HttpResponseError

    try:
        session = project.agents.create_session(
            name, version_indicator=VersionRefIndicator(agent_version=version)
        )
    except HttpResponseError as exc:
        raise SystemExit(
            f"{name} version {version} is active but can't start a session: {exc.message}"
        ) from None
    session_id = session.as_dict().get("agent_session_id") or session.as_dict().get(
        "id"
    )
    project.agents.delete_session(name, session_id)


def main(argv: list[str] | None = None, credential: Any | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create or update the demo hosted agent."
    )
    parser.add_argument(
        "--agent-dir",
        type=Path,
        default=AGENT_DIR,
        help="Folder with agent.yaml and src/.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=1200,
        help="Seconds to wait for the version to start.",
    )
    parser.add_argument(
        "--environment", help="azd environment name (default: the selected one)."
    )
    args = parser.parse_args(argv)

    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import (
        CodeConfiguration,
        HostedAgentDefinition,
        ProtocolVersionRecord,
    )
    from azure.core.exceptions import ResourceNotFoundError

    env = get_azd_env(args.environment)
    require(env, ["FOUNDRY_PROJECT_ENDPOINT"])
    spec = load_definition(args.agent_dir)
    name, description = spec["name"], spec.get("description", "")
    code_zip = build_code_zip(code_files(args.agent_dir))
    content_hash = hashlib.sha256(code_zip).hexdigest()
    desired = build_definition(spec, env, content_hash)

    credential = credential or default_credential()
    ensure_project_reachable(FoundryClient(env["FOUNDRY_PROJECT_ENDPOINT"], credential))

    with AIProjectClient(
        endpoint=env["FOUNDRY_PROJECT_ENDPOINT"], credential=credential
    ) as project:
        try:
            latest = project.agents.get(name).versions.latest
        except ResourceNotFoundError:
            latest = None
        current = (
            latest.definition.as_dict()
            if latest is not None and latest.definition
            else None
        )

        if (
            definition_matches(current, desired)
            and (latest.description or "") == description
        ):
            version = str(latest.version)
            print(
                f"No change: {name} version {version} already runs code {content_hash[:12]}."
            )
        else:
            code = desired["code_configuration"]
            definition = HostedAgentDefinition(
                cpu=desired["cpu"],
                memory=desired["memory"],
                environment_variables=desired["environment_variables"],
                protocol_versions=[
                    ProtocolVersionRecord(**p) for p in desired["protocol_versions"]
                ],
                code_configuration=CodeConfiguration(
                    runtime=code["runtime"],
                    entry_point=code["entry_point"],
                    dependency_resolution=code["dependency_resolution"],
                ),
            )
            stream = io.BytesIO(code_zip)
            stream.name = "code.zip"  # The SDK requires a stream name ending in .zip.
            created = project.agents.create_version_from_code(
                name,
                definition=definition,
                code=stream,
                code_zip_sha256=content_hash,
                description=description,
            )
            version = str(created.version)
            print(
                f"{'Created' if latest is None else 'Updated'}: {name} version {version} "
                f"(code {content_hash[:12]}). Waiting for the build and start..."
            )
        _wait_until_active(project, name, version, args.timeout)
        _check_session_starts(project, name, version)
        identity = project.agents.get(name).instance_identity
        principal_id = getattr(identity, "principal_id", None) or ""
        print(
            f"Active: {name} version {version} (a test session started and was closed)."
        )
        print(f"Agent identity object ID: {principal_id or '(not returned yet)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
