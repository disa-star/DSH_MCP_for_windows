# Optional local mTLS mode

This project does not configure, start, or modify Tailscale, Funnel, or any Bridge. Its default `local_stack.py` path is loopback-only and has no mTLS listener. The template here is a **template-only** starting point for a user who already operates their own public edge.

## What the user must supply

- a hostname and a certificate/key for the Caddy listener;
- a client CA that the user controls;
- one exact client certificate SAN to accept;
- explicit loopback backend routes, represented by the template placeholders `{{MTLS_BACKEND}}` and `{{UNKNOWN_ROUTE}}`.

Never use a public root CA or a wildcard trust policy as a substitute for an intentional client trust policy. The template requires client authentication and the exact SAN expression. With no Bridge route, the unknown-route handler must deny the request (`respond 404`); do not leave a catch-all reverse proxy.

`tests/validate_mtls.py` renders a template into a caller-provided location and runs `caddy validate` only. It does not start a listener and is not a public-client acceptance test. Generate test certificates using a throwaway test CA in a scratch directory. Do not use, copy, or commit any production CA or client certificate.

## Funnel scope

Funnel and Tailscale are out of scope for this release's installer, local launcher, and tests. A future public deployment must separately follow the user's Tailscale permissions, public-hostname policy, and certificate lifecycle. No production or existing Funnel/Tailscale configuration is read or changed by this project.
