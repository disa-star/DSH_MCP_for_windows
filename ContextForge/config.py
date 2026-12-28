import json
import os
import secrets
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
PYTHON_PACKAGES = ROOT / ".runtime" / "python"
VENV_PYTHON = ROOT.parent / ".venv" / "Scripts" / "python.exe"
NODE = Path(os.environ.get("NODE", r"C:\Program Files\nodejs\node.exe"))
DSH_HOME = Path(os.environ.get("DSH_HOME", str(Path.home() / ".dsh")))
DSH_NPM = Path(
    os.environ.get(
        "DSH_NPM",
        str(Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
            / "npm" / "node_modules" / "@deepseek-ai" / "dsh" / "lib" / "bin.js"),
    )
)
DSH_SOCKS5 = ROOT.parent / "dsh-web-acp-socks5"
DSH_WEB_SHORTCUT = Path(os.environ.get("DSH_WEB_SHORTCUT", str(ROOT.parent / "DSH-Web.url")))
COMMANDER = ROOT / "node_modules" / "@wonderwhy-er" / "desktop-commander" / "dist" / "index.js"
AUTH_FILE = DATA / "local-credentials.json"
ADMIN_EMAIL = os.environ.get("CONTEXTFORGE_ADMIN_EMAIL", "admin@example.com")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def resolve_path(value):
    return (ROOT / os.path.expandvars(value)).resolve()


def settings():
    value = read_json(ROOT / "settings.json")
    value.setdefault("dsh_web_port", 3081)
    value.setdefault("dsh_idle_seconds", 300)
    runtime = value.setdefault("dsh_runtime", "socks5")
    home = Path(value.get("dsh_home", DSH_HOME))
    if not home.is_absolute():
        raise ValueError("dsh_home must be an absolute path")
    value["dsh_home"] = home.resolve()
    if runtime == "socks5":
        value["dsh_binary"] = DSH_SOCKS5 / "apps" / "cli" / "lib" / "bin.js"
        value["dsh_integration"] = DSH_SOCKS5 / "integration"
    elif runtime == "npm":
        value["dsh_binary"] = DSH_NPM
        value["dsh_integration"] = ROOT.parent / "dsh-web-acp" / "integration"
    else:
        raise ValueError("dsh_runtime must be socks5 or npm")
    for name in ("gateway_port", "backend_port", "dsh_web_port"):
        if type(value[name]) is not int or not 1024 <= value[name] <= 65535:
            raise ValueError(f"Invalid {name}")
    if len({value["gateway_port"], value["backend_port"], value["dsh_web_port"]}) != 3:
        raise ValueError("ContextForge, MCP backends and DSH Web must use different ports")
    if type(value["dsh_idle_seconds"]) is not int or not 1 <= value["dsh_idle_seconds"] <= 86400:
        raise ValueError("dsh_idle_seconds must be between 1 and 86400")
    value["workspace"] = resolve_path(value["workspace"])
    value["acp_workspace_roots"] = [resolve_path(root) for root in value["acp_workspace_roots"]]
    return value


def credentials():
    if not AUTH_FILE.exists():
        DATA.mkdir(parents=True, exist_ok=True)
        values = {
            "admin_email": ADMIN_EMAIL,
            "admin_password": f"Cf!7{secrets.token_urlsafe(28)}",
            "jwt_key": secrets.token_urlsafe(48),
            "auth_encryption_secret": secrets.token_urlsafe(48),
            "backend_token": secrets.token_urlsafe(48),
            "disabled_basic_password": f"Cf!7{secrets.token_urlsafe(28)}",
            "default_user_password": f"Cf!7{secrets.token_urlsafe(28)}",
        }
        try:
            with AUTH_FILE.open("x", encoding="utf-8") as file:
                json.dump(values, file, indent=2)
        except FileExistsError:
            pass
    return read_json(AUTH_FILE)
