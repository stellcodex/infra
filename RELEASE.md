# STELLCODEX — Git Source Snapshot

`system.release.json` selects a source snapshot: a full SHA for StellCodex,
STELL.AI and Orchestra, and the infra manifest's own commit (`self`).
The checked-out values are printed by the canonical deploy preflight. CI
validates the manifest and Compose inputs with those exact checkouts.

This pins Git sources, not container image digests, OS package mirrors,
environment secrets, or Drive/PostgreSQL state. Do not treat the manifest as a
live deployment record or a passed cross-service product test.

When preparing a new release, update the relevant source SHAs together, check
the expected runtime definitions in CI, and run the product and restore smoke
tests separately before approving deployment. Keep the infra commit and
preflight SHA output with the release evidence.
