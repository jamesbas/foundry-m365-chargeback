"""Send optional control traffic to the agents through AzureRbac (BUILD-SPEC 12.2 step 12).

Run from inside the VNet (jump box, VPN or ExpressRoute):
    python scripts/60-direct-control-calls.py [--agent NAME ...] [--count 2]

Control calls go straight to each agent's endpoint with the operator's Entra token, so their
traces can be compared with Teams and Copilot traffic, and so both deployed models get usage
when no licensed test user is available:
- prompt agents: POST {project}/agents/{name}/endpoint/protocols/openai/responses
- hosted agents: POST {project}/agents/{name}/endpoint/protocols/activityprotocol with one
  message Activity on channel "control". from.aadObjectId and the tenant ID are the operator's
  own (oid and tid claims of their token), so the C4 span is attributed to the operator. The
  value is an attribution hint, never an authorization decision. The endpoint answers 202 and
  the agent's reply to the synthetic conversation isn't delivered (by design).
Routes from Learn ("Migrate hosted agents", "Configure and share your agent").

Writes out/control-calls.json (time, agent, kind, conversation ID, HTTP status) for the probes in
script 70. Prompts are fixed synthetic questions; never prints prompts, replies or tokens.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.azd_env import get_azd_env, require
from lib.foundry import (
    FOUNDRY_SCOPE,
    FoundryClient,
    default_credential,
    ensure_project_reachable,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_AGENTS = ("demo-prompt-agent", "demo-hosted-agent")
CONTROL_CHANNEL = "control"
# A Bot Framework service URL: the Activity endpoint rejects URLs it doesn't recognize (seen in M9).
DEFAULT_SERVICE_URL = "https://smba.trafficmanager.net/amer/"
PROMPTS = (
    "Control call: in one sentence, what is showback?",
    "Control call: in one sentence, what is chargeback?",
    "Control call: name one way to lower model token cost.",
)


def token_claims(token: str) -> dict[str, Any]:
    """Decode the JWT payload without validating it (labels only, never authorization)."""
    try:
        payload = token.split(".")[1]
        padded = payload + "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(padded))
    except (IndexError, ValueError):
        return {}


def agent_kind(agent: dict[str, Any]) -> str:
    latest = (agent.get("versions") or {}).get("latest") or {}
    return str((latest.get("definition") or {}).get("kind", ""))


def activity_body(
    text: str,
    conversation_id: str,
    user_oid: str,
    user_name: str,
    tenant_id: str,
    service_url: str = DEFAULT_SERVICE_URL,
) -> dict[str, Any]:
    """A minimal message Activity for the native Activity endpoint.

    The endpoint (seen in M9) rejects a serviceUrl it doesn't recognize ("Activity serviceUrl
    is not allowed"), and BotServiceRbac needs the caller's Entra tenant ID ("requires a valid
    Entra tenant id for the activity caller"). The reply to the synthetic conversation can't be
    delivered; the agent's handler catches that.
    """
    return {
        "type": "message",
        "id": str(uuid.uuid4()),
        "timestamp": datetime.now(UTC).isoformat(),
        "channelId": CONTROL_CHANNEL,
        "serviceUrl": service_url,
        "from": {
            "id": f"control-{user_oid}",
            "name": user_name,
            "aadObjectId": user_oid,
            "tenantId": tenant_id,
        },
        "recipient": {"id": "agent", "name": "agent"},
        "conversation": {"id": conversation_id, "tenantId": tenant_id},
        "channelData": {"tenant": {"id": tenant_id}},
        "text": text,
        "locale": "en-US",
    }


def responses_body(text: str) -> dict[str, Any]:
    return {"input": text, "stream": False, "store": False}


def send(
    client: FoundryClient,
    name: str,
    kind: str,
    text: str,
    claims: dict[str, Any],
    retries: int = 0,
) -> dict[str, Any]:
    """One control call. Retries 5xx responses from prompt agents: MCP tool calls through the data
    proxy can fail intermittently (template 19 testing guide, BUILD-SPEC 7.3). Hosted-agent calls
    are never retried: the Activity endpoint can return 500 (for example on a cold start) after
    the turn already ran, so a retry runs and charges a second turn (seen in M12)."""
    if kind == "hosted":
        retries = 0
    conversation_id = f"control-{uuid.uuid4()}"
    sent = datetime.now(UTC).isoformat()
    if kind == "hosted":
        path = f"/agents/{name}/endpoint/protocols/activityprotocol"
        body = activity_body(
            text,
            conversation_id,
            str(claims.get("oid", "")),
            "control operator",
            str(claims.get("tid", "")),
        )
    else:
        path = f"/agents/{name}/endpoint/protocols/openai/responses"
        body = responses_body(text)
    attempts = 0
    while True:
        attempts += 1
        response = client.request("POST", path, json_body=body, timeout=180)
        if response.status_code < 500 or attempts > retries:
            break
        time.sleep(5 * attempts)
    return {
        "time": sent,
        "agent": name,
        "kind": kind or "prompt",
        "conversationId": conversation_id if kind == "hosted" else "",
        "status": response.status_code,
        "attempts": attempts,
        "error": error_summary(response) if response.status_code >= 400 else "",
    }


def error_summary(response: Any) -> str:
    """The service's error code and message (never the request or reply), capped at 300 chars."""
    try:
        error = response.json().get("error") or {}
    except ValueError:
        return ""
    if not isinstance(error, dict):
        return str(error)[:300]
    return f"{error.get('code', '')}: {error.get('message', '')}"[:300]


def main(argv: list[str] | None = None, credential: Any | None = None) -> int:
    parser = argparse.ArgumentParser(description="Send control calls to the agents.")
    parser.add_argument(
        "--agent",
        action="append",
        help=f"Agent name (repeatable). Default: {', '.join(DEFAULT_AGENTS)}.",
    )
    parser.add_argument(
        "--count", type=int, default=2, help="Calls per agent (default 2)."
    )
    parser.add_argument(
        "--pause-sec", type=float, default=5.0, help="Pause between calls."
    )
    parser.add_argument(
        "--question",
        help="Ask this instead of the built-in prompts, for example a data question for the mock tool (M11).",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=2,
        help="Retries on HTTP 5xx for prompt agents (default 2). Hosted-agent calls aren't retried.",
    )
    parser.add_argument(
        "--environment", help="azd environment name (default: the selected one)."
    )
    args = parser.parse_args(argv)

    env = get_azd_env(args.environment)
    endpoint = require(env, ["FOUNDRY_PROJECT_ENDPOINT"])["FOUNDRY_PROJECT_ENDPOINT"]
    credential = credential or default_credential()
    client = FoundryClient(endpoint, credential)
    ensure_project_reachable(client)
    claims = token_claims(credential.get_token(FOUNDRY_SCOPE).token)

    results = []
    for name in args.agent or DEFAULT_AGENTS:
        agent = client.request("GET", f"/agents/{name}")
        if agent.status_code != 200:
            print(f"Skipped {name}: GET returned HTTP {agent.status_code}.")
            continue
        kind = agent_kind(agent.json())
        for i in range(args.count):
            text = args.question or PROMPTS[i % len(PROMPTS)]
            result = send(client, name, kind, text, claims, args.retries)
            results.append(result)
            print(
                f"{name} ({result['kind']}): call {i + 1} returned HTTP {result['status']} after {result['attempts']} attempt(s)."
                + (f" {result['error']}" if result["error"] else "")
            )
            time.sleep(args.pause_sec)

    out = REPO_ROOT / "out" / "control-calls.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    previous = json.loads(out.read_text(encoding="utf-8")) if out.exists() else []
    out.write_text(json.dumps(previous + results, indent=2), encoding="utf-8")
    failed = [r for r in results if r["status"] >= 400]
    print(
        f"Sent {len(results)} control call(s), {len(failed)} failed. Logged to {out.relative_to(REPO_ROOT)}."
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
