import os

from config import DATA, credentials, settings


def gateway_environment():
    config = settings()
    auth = credentials()
    database = (DATA / "gateway.sqlite3").as_posix()
    # The gateway only talks to the loopback backend. Ambient proxy variables
    # can break httpx's URL parsing (for example an IPv6 NO_PROXY entry).
    for name in list(os.environ):
        if name.upper() in {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"}:
            os.environ.pop(name, None)
    os.environ.update({
        "HOST": "127.0.0.1", "PORT": str(config["gateway_port"]),
        "DATABASE_URL": f"sqlite:///{database}", "CACHE_TYPE": "memory",
        "JWT_SECRET_KEY": auth["jwt_key"], "AUTH_ENCRYPTION_SECRET": auth["auth_encryption_secret"],
        "PLATFORM_ADMIN_EMAIL": auth["admin_email"], "PLATFORM_ADMIN_PASSWORD": auth["admin_password"],
        "PLATFORM_ADMIN_FULL_NAME": "Local ContextForge Administrator",
        "DEFAULT_USER_PASSWORD": auth["default_user_password"], "ADMIN_REQUIRE_PASSWORD_CHANGE_ON_BOOTSTRAP": "false",
        "BASIC_AUTH_PASSWORD": auth["disabled_basic_password"], "API_ALLOW_BASIC_AUTH": "false",
        "JWT_ISSUER": "contextforge-windows-local", "JWT_AUDIENCE": "contextforge-windows-local-api",
        "MCPGATEWAY_UI_ENABLED": "true", "MCPGATEWAY_ADMIN_API_ENABLED": "true", "AUTH_REQUIRED": "true",
        "SSRF_ALLOW_LOCALHOST": "true", "SSRF_ALLOW_PRIVATE_NETWORKS": "false",
        "LOG_LEVEL": "WARNING", "MCP_CLIENT_CONNECT_MODE": "legacy", "SECURE_COOKIES": "false",
        "OTEL_ENABLE_OBSERVABILITY": "false", "MCPGATEWAY_CATALOG_ENABLED": "false",
        "LLM_API_PREFIX": "/llm/v1",
    })
    return config


def serve():
    config = gateway_environment()
    import uvicorn

    uvicorn.run("mcpgateway.main:app", host="127.0.0.1", port=config["gateway_port"], workers=1,
                log_level="warning", access_log=False, proxy_headers=False)
