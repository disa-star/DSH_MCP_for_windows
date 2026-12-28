import asyncio
import contextlib
import json
import os
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from config import DSH_WEB_SHORTCUT, NODE


class AcpError(RuntimeError):
    pass


class DshAcp:
    """One stdio connection shared by the MCP adapter for the backend lifetime."""

    def __init__(self, config):
        self.config = config
        self.process = None
        self.reader = None
        self.web_ready = None
        self.start_lock = asyncio.Lock()
        self.write_lock = asyncio.Lock()
        self.request_id = 0
        self.pending = {}
        self.initialize_result = None
        self.sessions = set()
        self.session_mounts = {}
        self.jobs = {}
        self.active = {}
        self.queues = {}
        self.admissions = defaultdict(asyncio.Lock)
        self.activations = defaultdict(asyncio.Lock)
        self.permissions = {}

    def cwd(self, value):
        pos = Path(value).resolve() if value else self.config["workspace"]
        if not pos.is_dir() or not any(pos.is_relative_to(root) for root in self.config["acp_workspace_roots"]):
            raise AcpError(f"Workspace is outside acp_workspace_roots or does not exist: {pos}")
        return str(pos)

    def mounts(self, names):
        catalog = self.config["acp_mcp_servers"]
        if any(name not in catalog for name in names):
            raise AcpError("An MCP mount name was not configured in settings.json")
        return [dict(catalog[name], name=name) for name in names]

    async def ensure(self):
        async with self.start_lock:
            if self.process and self.process.returncode is None and self.initialize_result is not None:
                return self.initialize_result
            if self.reader is not None:
                await self.reader
            binary = self.config["dsh_binary"]
            integration = self.config["dsh_integration"]
            launch = integration / "start-web-acp.mjs"
            patch = integration / "web-acp.patch.yml"
            for required in (binary, NODE, launch, patch):
                if not required.is_file():
                    raise AcpError(f"Required DSH runtime file was not found: {required}")
            env = {**os.environ, "DSH_HOME": str(self.config["dsh_home"]), "DSH_TELEMETRY_MODE": "DISABLED"}
            env["DSH_SHARED_IDLE_MS"] = str(1000 * self.config["dsh_idle_seconds"])
            self.web_ready = asyncio.Event()
            extra = [arg for arg in (os.environ.get("DSH_EXTRA_PATCH", ""),) if arg]
            process = await asyncio.create_subprocess_exec(
                str(NODE), "--experimental-transform-types", str(launch), str(binary), "--profile", "web",
                "--patch", str(patch), *[item for path in extra for item in ("--patch", path)],
                "--host", "127.0.0.1", "--port", str(self.config["dsh_web_port"]), "--no-open",
                cwd=self.config["workspace"], env=env,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, limit=8 * 1024 * 1024,
            )
            self.process = process
            self.reader = asyncio.create_task(self.read(process))
            try:
                self.initialize_result = await self.request("initialize", {
                    "protocolVersion": 1, "clientCapabilities": {},
                    "clientInfo": {"name": "contextforge-dsh-adapter", "version": "1.0.0"},
                })
                await asyncio.wait_for(self.web_ready.wait(), 25)
            except BaseException:
                if process.returncode is None:
                    process.kill()
                await self.reader
                raise
            return self.initialize_result

    async def send(self, message):
        process = self.process
        if process is None or process.returncode is not None:
            raise AcpError("DSH ACP connection is closed")
        async with self.write_lock:
            process.stdin.write((json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False) + "\n").encode())
            await process.stdin.drain()

    def next_id(self):
        self.request_id += 1
        return self.request_id

    async def request(self, method, params, timeout=25, req_id=None):
        request_id = self.next_id() if req_id is None else req_id
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = future
        try:
            await self.send({"id": request_id, "method": method, "params": params})
            return await asyncio.wait_for(future, timeout)
        finally:
            self.pending.pop(request_id, None)

    async def notify(self, method, params):
        await self.send({"method": method, "params": params})

    def publish_web_shortcut(self, line):
        prefix = b"dsh web: "
        if not line.startswith(prefix) or self.web_ready.is_set():
            return
        url = line[len(prefix):].decode("utf-8").strip()
        target = urlsplit(url)
        if (target.scheme != "http" or target.hostname != "127.0.0.1"
                or target.port != self.config["dsh_web_port"] or target.path != "/"
                or target.username or target.password or not target.query
                or any(character.isspace() for character in url)):
            return
        temporary = DSH_WEB_SHORTCUT.with_suffix(f".{os.getpid()}.tmp")
        try:
            temporary.write_text(f"[InternetShortcut]\nURL={url}\n", encoding="utf-8")
            os.replace(temporary, DSH_WEB_SHORTCUT)
        finally:
            temporary.unlink(missing_ok=True)
        self.web_ready.set()
        print(f"Local DSH Web: open {DSH_WEB_SHORTCUT}", flush=True)

    async def read(self, process):
        try:
            while line := await process.stdout.readline():
                try:
                    message = json.loads(line)
                except (ValueError, UnicodeError):
                    self.publish_web_shortcut(line)
                    continue
                if not isinstance(message, dict):
                    continue
                if "method" in message:
                    await self.handle_notification(message)
                    continue
                future = self.pending.get(message.get("id"))
                if future is None or future.done():
                    continue
                error = message.get("error")
                if error:
                    future.set_exception(AcpError(f"ACP {error.get('code')}: {error.get('message')}"))
                else:
                    future.set_result(message.get("result"))
        except (OSError, ValueError):
            pass
        finally:
            if process.returncode is None:
                process.kill()
            await process.wait()
            self.initialize_result = None
            self.sessions.clear()
            self.permissions.clear()
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(AcpError("DSH ACP disconnected; use session_resume to reopen a saved session"))

    async def handle_notification(self, message):
        method = message["method"]
        params = message.get("params") or {}
        session_id = params.get("sessionId")
        if method == "session/request_permission":
            key = str(uuid4())
            self.permissions[key] = {"permission_id": key, "request_id": message["id"], "session_id": session_id,
                                     "tool_call": params.get("toolCall"), "options": params.get("options", [])}
        elif method == "session/update":
            update = params.get("update", {})
            job_id = self.active.get(session_id)
            if job_id and update.get("sessionUpdate") == "agent_message_chunk":
                chunk = update.get("content", {}).get("text", "")
                self.jobs[job_id]["answer"] = (self.jobs[job_id]["answer"] + chunk)[-64000:]
        elif "id" in message:
            await self.send({"id": message["id"], "error": {"code": -32601, "message": "Unsupported ACP client method"}})

    async def reply_permission(self, permission_id, option_id=None):
        permission = self.permissions.get(permission_id)
        if permission is None:
            raise AcpError("Unknown or expired permission request")
        if option_id is not None and option_id not in {option["optionId"] for option in permission["options"]}:
            raise AcpError("option_id must be one of the options ACP offered")
        outcome = {"outcome": "cancelled"} if option_id is None else {"outcome": "selected", "optionId": option_id}
        self.permissions.pop(permission_id)
        await self.send({"id": permission["request_id"], "result": {"outcome": outcome}})
        return {"answered": permission_id, **outcome}

    def require_session(self, session_id):
        if session_id not in self.sessions:
            raise AcpError("Session is not open in this ACP connection. Use session_new or session_resume.")

    async def describe_session(self, session_id):
        await self.ensure()
        description = await self.request("_dsh/session/describe", {"sessionId": session_id})
        description["cwd"] = self.cwd(description["cwd"])
        return description

    async def open_session(self, session_id, cwd=None, mount_names=None):
        async with self.activations[session_id]:
            description = await self.describe_session(session_id)
            if mount_names is not None:
                mounts = self.mounts(mount_names)
            else:
                mounts = self.session_mounts.get(session_id, [])
            result = await self.request("session/resume", {"sessionId": session_id,
                                        "cwd": self.cwd(cwd) if cwd else description["cwd"], "mcpServers": mounts})
            self.sessions.add(session_id)
            if mounts:
                self.session_mounts[session_id] = mounts
            elif mount_names is not None:
                self.session_mounts.pop(session_id, None)
            return result

    async def submit_context(self, session_id, text, *, steer):
        async with self.admissions[session_id]:
            if steer and (await self.describe_session(session_id))["status"] != "running":
                raise AcpError("This session is idle; send a normal prompt instead.")
            await self.open_session(session_id)
            method = "_dsh/session/steer" if steer else "_dsh/session/inject"
            result = await self.request(method, {"sessionId": session_id, "text": text})
            return {"session_id": session_id, "accepted": True, "message_id": result["messageId"]}

    async def start_prompt(self, session_id, content):
        async with self.admissions[session_id]:
            await self.describe_session(session_id)
            return self.queue_prompt(session_id, content)

    def queue_prompt(self, session_id, content):
        if len(self.jobs) >= 200:
            for key, row in list(self.jobs.items()):
                if row["status"] not in ("queued", "running"):
                    self.jobs.pop(key)
                    break
            else:
                raise AcpError("Too many queued or running prompts")
        job_id = str(uuid4())
        job = {"job_id": job_id, "session_id": session_id, "status": "queued",
               "queued_at": datetime.now(timezone.utc).isoformat(), "answer": ""}
        self.jobs[job_id] = job
        queue = self.queues.get(session_id)
        if queue is None:
            queue = self.queues[session_id] = deque()
            job.update(status="running", started_at=datetime.now(timezone.utc).isoformat())
            asyncio.create_task(self.drain_prompts(session_id, queue))
        queue.append((job, content))
        return dict(job)

    async def drain_prompts(self, session_id, queue):
        try:
            while queue:
                job, content = queue.popleft()
                if job["status"] == "cancelled":
                    continue
                if job["status"] == "queued":
                    job.update(status="running", started_at=datetime.now(timezone.utc).isoformat())
                self.active[session_id] = job["job_id"]
                await self.run_prompt(job, content)
        finally:
            self.queues.pop(session_id, None)

    async def run_prompt(self, job, content):
        session_id = job["session_id"]
        try:
            await self.open_session(session_id)
            if job.get("cancel_pending"):
                job["status"] = "cancelled"
                return
            job["request_id"] = self.next_id()
            result = await self.request("session/prompt", {"sessionId": session_id, "prompt": content},
                                        timeout=None, req_id=job["request_id"])
            job.update(status="finished", acp_result=result)
        except Exception as error:
            job.update(status="error", error=str(error))
        finally:
            self.active.pop(session_id, None)
            for key, permission in list(self.permissions.items()):
                if permission["session_id"] == session_id:
                    self.permissions.pop(key)
            job["ended_at"] = datetime.now(timezone.utc).isoformat()

    async def cancel_job(self, job_id):
        job = self.jobs.get(job_id)
        if job is None or job["status"] not in ("queued", "running"):
            raise AcpError("No queued or running prompt for this job_id")
        if job["status"] == "queued":
            job.update(status="cancelled", ended_at=datetime.now(timezone.utc).isoformat())
        elif job.get("request_id") is None:
            job["cancel_pending"] = True
        else:
            await self.notify("$/cancel_request", {"requestId": job["request_id"]})
        return {"cancel_requested": job_id}

    async def close(self):
        if self.process and self.process.returncode is None:
            self.process.stdin.close()
            try:
                await asyncio.wait_for(self.process.wait(), 3)
            except TimeoutError:
                if self.process.returncode is None:
                    self.process.kill()
        if self.reader:
            with contextlib.suppress(asyncio.CancelledError):
                await self.reader
