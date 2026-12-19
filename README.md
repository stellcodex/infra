# INFRA

Deployment and runtime infrastructure for STELLCODEX.

## Role in System

INFRA is responsible for deployment, networking, and operational stability across the STELLCODEX ecosystem.

It manages:
- Docker environments
- service networking
- reverse proxy alignment
- production runtime consistency
- deployment lifecycle

## System Position

- STELLCODEX → product/workflow surface  
- STELL.AI → intelligence authority  
- ORCHESTRA → execution authority  
- INFRA → infrastructure authority  

## Responsibility

- ensure services are reachable
- maintain runtime consistency
- manage deployment and rebuild flow
- preserve clean infrastructure boundaries

## Rules

- no business logic
- no intelligence logic
- no workflow/state ownership

## Related

- `stellcodex/stellcodex`
- `stellcodex/stell-ai`
- `stellcodex/orchestra`
- `stellcodex/stell-assistant`

## Operating the stack

See [the canonical system entrypoint](SYSTEM_ENTRYPOINT.md) for pinned checkouts,
Compose preflight, and the deploy procedure.
