"""Plan, create, resume or update the reader-owned Harbour Power Demo Voice Agent."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

from power_utility import (
    MODEL, ROOT, VOICE, FoundryAgents, check_definition, configured_definition, fingerprint,
    is_current, new_bindings, project_endpoint, read_bindings, write_bindings,
)

DESCRIPTION = "Fictional Hong Kong power utility voice sample; synthetic FAQ, no account tools."


def start_bindings(path: Path, endpoint: str) -> dict:
    """Return existing setup output, or create it before any cloud write."""
    if path.exists():
        return read_bindings(path, endpoint)
    data = new_bindings(endpoint)
    # Persist the Agent name first. If setup stops after a cloud write, the
    # next run reuses the same name instead of leaving an unknown Agent behind.
    with path.open("x", encoding="utf-8"):
        pass
    write_bindings(path, data)
    return data


async def publish(agents: FoundryAgents, path: Path, data: dict, expected: dict) -> None:
    name = data["agent_name"]
    action = "Published a new version of" if data["agent_version"] else "Created"
    async with asyncio.timeout(90):
        version = await agents.create_version(name, expected, DESCRIPTION)
        check_definition(await agents.get_definition(name, version), expected)
        await agents.enable(name)
    write_bindings(path, {**data, "agent_version": version, "definition_sha256": fingerprint(expected)})
    print(f"{action} {name}, version {version} ({MODEL} / {VOICE}, no voice_locale).")


async def create(endpoint: str, path: Path, mode: str, expected: dict) -> None:
    import aiohttp
    from azure.core.exceptions import AzureError
    from azure.identity.aio import AzureCliCredential, DefaultAzureCredential

    data = start_bindings(path, endpoint)
    if is_current(data, expected):
        print("Local bindings are current. No Azure changes made.")
        return
    async with (
        AzureCliCredential() if mode == "cli" else DefaultAzureCredential()
    ) as credential, aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60), trust_env=True) as http:
        try:
            await publish(FoundryAgents(endpoint, credential, http), path, data, expected)
        except (aiohttp.ClientError, AzureError, TimeoutError, ValueError) as error:
            raise RuntimeError(
                f"Setup stopped ({type(error).__name__}). {path.name} keeps the planned Agent name; "
                "rerun the same command to resume."
            ) from None


def print_plan(path: Path) -> None:
    try:
        endpoint = project_endpoint(os.getenv("AZURE_AI_PROJECT_ENDPOINT", ""))
        expected = configured_definition()
    except ValueError as error:
        print(f"Configuration incomplete: {error}")
        return
    data = None
    if path.exists():
        try:
            data = read_bindings(path, endpoint)
        except (OSError, ValueError) as error:
            print(f"Local bindings were not read: {error}")
    if data and is_current(data, expected):
        state = f"current ({data['agent_name']} version {data['agent_version']}); no change"
    elif data and data["agent_version"]:
        state = f"publish a new version of {data['agent_name']}"
    else:
        state = "create and enable one managed Voice Agent"
    tool = expected["tools"][0]
    auth = f"project connection {tool['project_connection_id']}" if "project_connection_id" in tool else "no connection"
    print(f"Plan for {MODEL} / {VOICE}: {state}")
    print(f"MCP tool: {tool['server_url']} ({auth})")
    print("No Azure request made. --create changes only this Agent; no infrastructure, connections or deployments.")


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--create", action="store_true", help="Explicitly permit Agent creation, updates and enablement.")
    parser.add_argument("--output", type=Path, default=Path(os.getenv("POWER_AGENT_BINDINGS", "bindings.local.json")))
    args = parser.parse_args()
    mode = os.getenv("AZURE_CREDENTIAL_MODE", "cli")
    if mode not in {"cli", "default"}:
        parser.error("AZURE_CREDENTIAL_MODE must be cli or default.")
    path = args.output if args.output.is_absolute() else ROOT / args.output
    if not path.name.endswith(".local.json") or path.name.endswith(".tmp.local.json"):
        parser.error("Use an ignored *.local.json output file, not a publishable config file.")
    if not args.create:
        print_plan(path)
        return
    try:
        endpoint = project_endpoint(os.getenv("AZURE_AI_PROJECT_ENDPOINT", ""))
        asyncio.run(create(endpoint, path, mode, configured_definition()))
        print("Keep the local bindings private. The Agent is retained; delete it in Foundry when no longer needed.")
    except KeyboardInterrupt:
        raise SystemExit("Setup interrupted. Rerun the same command to resume.") from None
    except (OSError, ValueError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
