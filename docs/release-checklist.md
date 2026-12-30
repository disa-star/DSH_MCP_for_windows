# Release checklist

1. Run `git status --porcelain` from a clean checkout; only intended release files must be staged. Confirm `.gitignore` excludes generated `dsh-web-acp-socks5/`, `.venv/`, `dsh-home/`, `ContextForge/.runtime/`, `ContextForge/node_modules/`, `ContextForge/data/`, `ContextForge/workspace/`, and `ContextForge/settings.json`.
2. Scan the checkout itself (not generated directories) for PEM private keys, token prefixes and high-entropy strings, Bearer/Authorization literals, credential-bearing URLs, user paths, IP/domain names, email literals, certificate paths, and long URL keys. Review the allowlisted public example email and test fixtures separately.
3. Confirm that no real CA, certificate, URL shortcut, API key, session, database, log, chat export, or production workspace is present.
4. Build from the pinned upstream tag plus all published patches, applied in filename order, in a clean directory. Do not rely on any existing runtime tree or running process.
5. Run local-only checks with a fresh `DSH_HOME`, fresh ContextForge `data/` and `workspace/`, non-conflicting loopback ports, and a local mock model. Do not use a real API key.
6. Run the Caddy template validation with a throwaway test CA in a separate scratch directory. Do not configure or start Tailscale/Funnel/Bridge.
7. Confirm files have the required upstream notices and that the project LICENSE covers only self-maintained code; third-party licenses and notices remain separate.
8. Only then consider creating a new public repository. Do not push from this checkout until the license status is resolved.
