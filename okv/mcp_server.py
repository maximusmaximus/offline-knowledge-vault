"""Zero-dependency Model Context Protocol (MCP 2024-11-05) JSON-RPC 2.0 stdio server for OKV.

Works out of the box with Hermes Agent, Claude Desktop, VSCodium/Continue, Cursor, or any
MCP-compatible client — 100% offline with zero external pip dependencies.

Exposes:
  - Tools: all OKV vault search, SQLite read-only SQL, Kiwix ZIM search/read, PDF/PNG export,
    Offline Image Search, Zero-LLM Multimodal Vector DB (`vector_search_multimodal`, `index_vault_vectors`),
    Smart Image-Gen Model Selection & Synthesis, PirateFace tracker,
    Field Manual Vault search, Resilience & Open-Education guide search (Hesperian, WHO EML, OpenStax),
    PLUS dynamic skill toggling (`list_agent_skills`, `toggle_skill`)
    and specialized sub-agent orchestration (`spawn_subagent`, `run_subagent`, `list_subagents`,
    `stop_subagent`).
  - Resources: `okv://soul/<template>` for every SOUL.md and `okv://skill/<skill_id>` for every SKILL.md.
  - Prompts: every specialized agent template rendered with its SOUL.md + currently enabled SKILL.md pack.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from . import DEFAULT_DB_NAME, __version__, find_root
from .agent_registry import (
    AGENT_TEMPLATES,
    MODULAR_SKILLS,
    SKILL_MAP,
    list_agent_templates,
    list_modular_skills,
    list_subagents,
    provision_agent_workspace,
    run_specialized_agent,
    spawn_specialized_agent,
    stop_subagent,
    toggle_modular_skill,
)
from .ai_harness import AIHarness, openai_tool_schemas
from .database import VaultDatabase


class OKVMCPServer:
    """In-process & stdio MCP JSON-RPC 2.0 server backed by an OKV vault directory."""

    PROTOCOL_VERSION = "2024-11-05"

    def __init__(
        self,
        *,
        vault_dir: Path | None = None,
        root: Path | None = None,
        ai_port: int = 8089,
        kiwix_port: int = 8080,
    ):
        self.root = Path(root or find_root()).expanduser().resolve()
        self.vault_dir = Path(vault_dir).expanduser().resolve() if vault_dir else None
        self.ai_port = ai_port
        self.kiwix_port = kiwix_port
        self.catalog_file = self.root / "catalog.yaml"
        self.status_file = self.root / "status" / "status.json"
        self.metrics_file = self.root / "status" / "metrics.json"
        db_path = (self.vault_dir / DEFAULT_DB_NAME) if (self.vault_dir and (self.vault_dir / DEFAULT_DB_NAME).exists()) else (self.root / DEFAULT_DB_NAME)
        self.db = VaultDatabase(db_path)
        self.ai = AIHarness(self.root, self.vault_dir, port=ai_port, kiwix_port=kiwix_port)

    def list_tools(self) -> list[dict[str, Any]]:
        """Return MCP-formatted tool definitions (inputSchema) for all OKV + orchestration tools."""
        mcp_tools: list[dict[str, Any]] = []
        for schema in openai_tool_schemas(allow_sql=True):
            fn = schema.get("function") or {}
            mcp_tools.append({
                "name": fn["name"],
                "description": fn.get("description") or "",
                "inputSchema": fn.get("parameters") or {"type": "object", "properties": {}},
            })
        return mcp_tools

    def list_resources(self) -> list[dict[str, Any]]:
        res: list[dict[str, Any]] = []
        for tid, tmpl in AGENT_TEMPLATES.items():
            res.append({
                "uri": f"okv://soul/{tid}",
                "name": f"SOUL: {tmpl['name']}",
                "description": tmpl["role"],
                "mimeType": "text/markdown",
            })
        for sk in MODULAR_SKILLS:
            res.append({
                "uri": f"okv://skill/{sk['id']}",
                "name": f"SKILL [{sk['domain']}]: {sk['name']}",
                "description": sk["instructions"][:140],
                "mimeType": "text/markdown",
            })
        return res

    def read_resource(self, uri: str) -> dict[str, Any]:
        if uri.startswith("okv://soul/"):
            tid = uri[len("okv://soul/"):]
            tmpl = AGENT_TEMPLATES.get(tid)
            if not tmpl:
                raise KeyError(f"Unknown soul resource: {uri}")
            return {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": tmpl["soul_md"]}]}
        if uri.startswith("okv://skill/"):
            sid = uri[len("okv://skill/"):]
            sk = SKILL_MAP.get(sid)
            if not sk:
                raise KeyError(f"Unknown skill resource: {uri}")
            txt = f"# {sk['name']} (`{sk['id']}` · domain `{sk['domain']}`)\n\n{sk['instructions']}\n\nTools: {', '.join(sk['recommended_tools'])}\n"
            return {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": txt}]}
        raise KeyError(f"Unsupported resource URI: {uri}")

    def list_prompts(self) -> list[dict[str, Any]]:
        return [
            {
                "name": f"agent-{tid}",
                "description": f"{tmpl['name']} — {tmpl['role']}",
                "arguments": [{"name": "task", "description": "Optional immediate user task", "required": False}],
            }
            for tid, tmpl in AGENT_TEMPLATES.items()
        ]

    def get_prompt(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        tid = name[len("agent-"):] if name.startswith("agent-") else name
        tmpl = AGENT_TEMPLATES.get(tid)
        if not tmpl:
            raise KeyError(f"Unknown prompt: {name}")
        sk_info = list_modular_skills(self.vault_dir, agent_id=tid, enabled_only=True)
        sk_text = "\n".join(f"- [{s['id']}] {s['name']}: {s['instructions']}" for s in sk_info["skills"])
        task = str((arguments or {}).get("task") or "").strip()
        msg = tmpl["soul_md"].strip() + "\n\n## Active Skills\n" + sk_text
        if task:
            msg += f"\n\n## Task\n{task}"
        return {
            "description": tmpl["role"],
            "messages": [{"role": "user", "content": {"type": "text", "text": msg}}],
        }

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        args = arguments or {}
        res = self.ai.execute_tool(
            name,
            args,
            db=self.db if self.db.exists() else None,
            catalog_file=self.catalog_file,
            status_file=self.status_file,
            metrics_file=self.metrics_file,
            allow_sql=True,
        )
        return {
            "content": [{"type": "text", "text": json.dumps(res, indent=2, ensure_ascii=False)}],
            "isError": not bool(res.get("ok", True)),
        }

    def handle_message(self, req: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single JSON-RPC 2.0 MCP message and return response dict (or None for notifications)."""
        method = req.get("method")
        req_id = req.get("id")
        params = req.get("params") or {}

        # Notifications have no id -> no response required
        if req_id is None and method in ("notifications/initialized", "notifications/cancelled"):
            return None

        try:
            if method == "initialize":
                result: Any = {
                    "protocolVersion": self.PROTOCOL_VERSION,
                    "capabilities": {
                        "tools": {"listChanged": True},
                        "resources": {"subscribe": False, "listChanged": True},
                        "prompts": {"listChanged": True},
                    },
                    "serverInfo": {"name": "offline-knowledge-vault-mcp", "version": __version__},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.list_tools()}
            elif method == "tools/call":
                result = self.call_tool(str(params.get("name") or ""), params.get("arguments") or {})
            elif method == "resources/list":
                result = {"resources": self.list_resources()}
            elif method == "resources/read":
                result = self.read_resource(str(params.get("uri") or ""))
            elif method == "prompts/list":
                result = {"prompts": self.list_prompts()}
            elif method == "prompts/get":
                result = self.get_prompt(str(params.get("name") or ""), params.get("arguments") or {})
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as ex:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": f"{type(ex).__name__}: {ex}"},
            }


def run_mcp_stdio(
    *,
    vault_dir: Path | None = None,
    root: Path | None = None,
    ai_port: int = 8089,
    kiwix_port: int = 8080,
) -> None:
    """Run the newline-delimited JSON-RPC 2.0 MCP server on stdin/stdout."""
    srv = OKVMCPServer(vault_dir=vault_dir, root=root, ai_port=ai_port, kiwix_port=kiwix_port)
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as ex:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(ex)}}
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue
        resp = srv.handle_message(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
