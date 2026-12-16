# Shared operations handoff
Status: STAGED; AWS connection and live probe are NOT verified.

- Owner: approves the protected AWS role/environment and all future service changes.
- ChatGPT: infrastructure review, branch test and incident verification.
- Sok: application improvements in separate development branches; do not activate this workflow, update AWS IAM, or deploy from this branch without owner approval and handoff.
- Single active operator for AWS management: coordinate in this file or the linked task record before acquiring production access. No simultaneous deploys.
- No main merges, production deployment, service restarts, credentials in Git, or unrestricted command document.
- Next gate: owner confirms the instance profile, SSM Online state, exact OIDC subject, branch restriction and required reviewer protection. Only then activate the pending workflow and validate run status.
- This document is a shared coordination record, not a confirmed direct messaging channel to Sok or a cross-repository lock.
