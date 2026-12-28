from typing import Annotated, Any

from mcp.server import MCPServer
from pydantic import Field

from acp_client import AcpError


def build_acp_server(acp):
    server = MCPServer("dsh-acp", version="1.0.0")

    @server.tool()
    async def acp_initialize() -> dict:
        """Start the persistent local DSH ACP process if needed; return protocol and capabilities."""
        return await acp.ensure()

    @server.tool()
    async def acp_authenticate(method_id: str | None = None) -> dict:
        """Run ACP authenticate. DSH itself requires no ACP authentication; model credentials are managed by DSH."""
        initialization = await acp.ensure()
        methods = initialization.get("authMethods") or []
        if method_id is None and not methods:
            return {"required": False, "methods": []}
        result = await acp.request("authenticate", {"methodId": method_id or methods[0]["id"]})
        return {"required": bool(methods), "result": result}

    @server.tool()
    async def session_new(cwd: str | None = None, mcp_servers: list[str] | None = None) -> dict:
        """Create a DSH session in an allowed workspace. Optional MCP mount names are configured locally."""
        await acp.ensure()
        result = await acp.request("session/new", {"cwd": acp.cwd(cwd), "mcpServers": acp.mounts(mcp_servers or [])})
        acp.sessions.add(result["sessionId"])
        if mcp_servers:
            acp.session_mounts[result["sessionId"]] = acp.mounts(mcp_servers)
        return result

    @server.tool()
    async def session_list(cwd: str | None = None, cursor: str | None = None) -> dict:
        """List durable DSH sessions. Pass the returned nextCursor to continue pagination."""
        await acp.ensure()
        params = {}
        if cwd:
            params["cwd"] = acp.cwd(cwd)
        if cursor:
            params["cursor"] = cursor
        return await acp.request("session/list", params)

    @server.tool()
    async def session_resume(session_id: str, cwd: str | None = None, mcp_servers: list[str] | None = None) -> dict:
        """Reopen or attach to a saved DSH session. The saved workspace is used when cwd is omitted."""
        return await acp.open_session(session_id, cwd, mcp_servers)

    @server.tool()
    async def session_close(session_id: str) -> dict:
        """Close this Agent, cancel in-flight work and flush its saved state. Other sessions stay open."""
        if session_id in acp.queues:
            raise AcpError("This session has queued or running prompts. Cancel those jobs or let them finish.")
        status = (await acp.describe_session(session_id))["status"]
        if status == "running":
            raise AcpError("This session is running. Cancel the activity or let it finish before closing.")
        result = {}
        if status == "idle":
            await acp.open_session(session_id)
            result = await acp.request("session/close", {"sessionId": session_id})
        acp.sessions.discard(session_id)
        acp.session_mounts.pop(session_id, None)
        return {"closed": session_id, "acp_result": result}

    @server.tool()
    async def session_set_config_option(session_id: str, config_id: str, value: str) -> dict:
        """Set an advertised model or reasoning_effort. Copy an opaque model value exactly from configOptions."""
        await acp.open_session(session_id)
        return await acp.request("session/set_config_option", {"sessionId": session_id, "configId": config_id, "value": value})

    @server.tool()
    async def session_prompt(session_id: str, text: str | None = None,
                             content: list[dict[str, Any]] | None = None) -> dict:
        """Queue a prompt by Session ID. Saved sessions reopen automatically and each session processes prompts in order."""
        if bool(text) == bool(content):
            raise AcpError("Supply exactly one of text or content")
        return await acp.start_prompt(session_id, content or [{"type": "text", "text": text}])

    @server.tool()
    async def session_followup(session_id: str, text: Annotated[str, Field(min_length=1, max_length=32_000)]) -> dict:
        """Queue an ordinary next-turn message via native agent.followup. The session reopens by ID if idle-released."""
        if not text.strip():
            raise AcpError("Message text is required.")
        return await acp.start_prompt(session_id, [{"type": "text", "text": text}])

    @server.tool()
    async def session_steer(session_id: str, text: Annotated[str, Field(min_length=1, max_length=32_000)]) -> dict:
        """Insert a user message at the next model step of a running DSH session. For idle sessions use session_prompt."""
        return await acp.submit_context(session_id, text, steer=True)

    @server.tool()
    async def session_inject(session_id: str, text: Annotated[str, Field(min_length=1, max_length=32_000)]) -> dict:
        """Inject extra model context with native agent.inject. This does not wake an idle session or schedule a turn."""
        if not text.strip():
            raise AcpError("Context text is required.")
        return await acp.submit_context(session_id, text, steer=False)

    @server.tool()
    def prompt_status(job_id: str) -> dict:
        """Read current status, collected answer and terminal ACP stopReason for a submitted prompt."""
        job = acp.jobs.get(job_id)
        if not job:
            raise AcpError("Unknown job_id in this launcher process")
        return dict(job)

    @server.tool()
    async def session_cancel(session_id: str) -> dict:
        """Cancel current DSH Agent activity using ACP session/cancel while keeping its session open."""
        description = await acp.describe_session(session_id)
        if description["status"] != "running":
            return {"cancel_requested": session_id, "was_running": False}
        await acp.open_session(session_id)
        await acp.notify("session/cancel", {"sessionId": session_id})
        return {"cancel_requested": session_id}

    @server.tool()
    async def cancel_request(job_id: str) -> dict:
        """Cancel a specific queued or running prompt."""
        return await acp.cancel_job(job_id)

    @server.tool()
    async def session_updates(session_id: str, after: Annotated[int, Field(ge=0)] = 0,
                              limit: Annotated[int, Field(ge=1, le=100)] = 30) -> dict:
        """Read recent DSH session progress from Web or MCP. Pass next_after for later updates to the same session."""
        await acp.describe_session(session_id)
        return await acp.request("_dsh/session/updates", {"sessionId": session_id, "after": after, "limit": limit})

    @server.tool()
    def permission_list(session_id: str | None = None) -> dict:
        """List pending ACP permission requests and their available choices. No approval is automatic."""
        return {"requests": [{key: value for key, value in row.items() if key != "request_id"}
                             for row in acp.permissions.values() if session_id is None or row["session_id"] == session_id]}

    @server.tool()
    async def permission_respond(permission_id: str, option_id: str | None = None) -> dict:
        """Forward an explicit operator decision using an offered optionId. Omit option_id to cancel the permission request."""
        return await acp.reply_permission(permission_id, option_id)

    return server
