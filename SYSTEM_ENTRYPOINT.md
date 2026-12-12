# STELLCODEX — System Entrypoint

All operator entrypoints and the integration gate use `deploy/docker-compose.yml`.
The repository-root Compose file is retired. Profile files list topology
metadata; the included Compose definition is the single-node process layout.
Providing a multi-node profile to a local Compose invocation does not create
a distributed deployment.

## Check out the source snapshot

From a clean checkout of the chosen **infra commit**, bootstrap its three
sibling repositories at the commits listed in `system.release.json`:

- Linux/macOS: `bash bootstrap.sh --locked`
- Windows: `./bootstrap.ps1 --locked` (Python 3 and Git must be installed).
- Use `--workspace PATH` for a separate location; existing Git checkouts are
  verified, not switched, reset, or overwritten.
- For intentional rolling development, use `--rolling` in a separate
  workspace. It is not a pinned release checkout.

The fourth pin, `infra: self`, resolves to the Git commit containing the
manifest. Use the exact infra commit (not the name `main`) when reconstructing
the same snapshot. `repos.lock.json` names repository locations and development
branches; it is not the release pin list.

## Validate and operate

1. Prepare a private Compose runtime env file from `deploy/.env.example` and
   set its repo roots to these checkouts.
2. Run `bash deploy.sh --env-file /path/to/runtime.env --check`. This reads
   the canonical Compose model, checks all build paths and exact Git revisions,
   and prints their four actual SHAs. It starts nothing and does not read backups.
3. Only on the intended deployment host, the same command without `--check`
   invokes the canonical operational deploy, including the configured Drive
   state pull and container recreation. `run.sh` is now an alias; it no longer
   copies a sample env file or takes down a separate stack. The former
   `deploy.sh <profile>` command is not supported.

CI renders the same Compose configuration using a sample env and pinned source
checkouts; passing is not evidence that a deployment or product smoke test ran.
The existing host edge/Nginx remains separate from the canonical application
Compose.
