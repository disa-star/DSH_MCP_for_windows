# Self-maintained code license status

The self-maintained files in this checkout are licensed under the MIT License, copyright 2026 The DSH ContextForge integration contributors; see the root `LICENSE`. This scope is limited to self-maintained code and does not relicense or replace third-party licenses.

Third-party components are not relicensed by this project:

- DeepSeek Harness and its modified packages: MIT; retain `LICENSES/DSH-LICENSE.txt` and `LICENSES/DSH-THIRD-PARTY-NOTICES.md` and keep per-package notices.
- Desktop Commander: MIT; `LICENSES/DesktopCommander-LICENSE.txt`.
- Caddy: Apache-2.0; `LICENSES/Caddy-LICENSE.txt`.
- mcp-contextforge-gateway and its transitive dependencies: Apache-2.0 for the gateway; preserve its license and generate a complete dependency notice/SBOM before distribution.
- Tailscale/Funnel: not redistributed in this checkout and not started by it. Its service terms, if a user later enables them, are separate.
- Any OpenAI/ChatGPT trust anchors, names, and marks are not bundled; user-supplied certificates and integrations must have their own authorization and legal basis.

Review the pnpm and npm lock dependency licenses and the Python dependency tree before publishing. The existing lockfiles are version locks, not a complete legal review.
