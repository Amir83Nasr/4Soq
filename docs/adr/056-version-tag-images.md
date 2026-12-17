# ADR 056 — Pull, store, and run images by version tag

Date: 2026-12-17 · Status: accepted

## Context

Production images were pulled by digest from the release body
([ADR 015](015-container-image-release-and-publishing.md),
[ADR 019](019-release-publication-after-image-verification.md)). On hosts running
an older checkout, pulled images showed up untagged (`repo:<none>`, 400 MB
each) and older versions accumulated. Operators also asked to pull, store, and
run images by their release version tag (for example
`ghcr.io/amir83nasr/chaharsooq-api:0.3.17`) so `docker ps` and the local image
list identify the active release.

## Decision

- The digest in the verified GitHub Release body remains the authoritative
  deployment identity. Nothing is pulled or replaced until the expected digest
  is known.
- `deploy.sh` derives the version tag `${repo}:${version}` from the release tag
  (or the image's `org.opencontainers.image.version` label for explicit digest
  arguments / pinned env refs), and refuses the deploy unless the registry tag
  resolves to the exact expected digest.
- Compose receives the version tag as `CHAHARSOQ_API_IMAGE` /
  `CHAHARSOQ_WEB_IMAGE`, so images are pulled, stored, and run by version tag.
  After `docker compose pull`, each local image's `RepoDigests` must contain
  the expected digest; otherwise the deploy fails before replacing containers.
- Release version tags are write-once (the release workflow already refuses to
  reuse a tag). If a tag no longer resolves to the released digest, the deploy
  fails closed.
- After the health gate, only `${repo}:${version}` is kept for each repository;
  older version tags and untagged images of the same repository are removed.
  Rollback deploys the previous version tag and re-verifies its digest from the
  previous release body.

## Consequences

- `docker ps`, `docker images`, and the dashboard header show the release
  version instead of `<none>`/digest references.
- Disk usage holds one API and one web image per deploy instead of accumulating
  untagged layers.
- A missing or mutated registry tag blocks deploy instead of running an
  unverified image; the release digest remains the trust anchor.
- `ensure_stack.sh` recovers image references from existing containers (now
  version tags) and derives `CHARSOOQ_RELEASE_VERSION` from the image label so
  a watchdog-recreated web container keeps the header version.
