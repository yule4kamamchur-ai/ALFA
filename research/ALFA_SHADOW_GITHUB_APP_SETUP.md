# ALFA private Shadow GitHub App setup

The private A/B/C transport must not depend on a user PAT. The workflow now
mints a short-lived installation token for exactly one repository on every
PAPER dispatch. The token is passed only to the two transport steps and is
not available to the market scanner.

## One-time owner setup

Create a GitHub App named `ALFA Shadow Writer`:

- Webhook: disabled (the App is used only for its installation token).
- Repository permissions: **Contents: Read and write**; **Metadata: Read-only**.
- Install the App only on `yule4kamamchur-ai/ALFA-SHADOW-LOG`.
- Do not grant access to ALFA, ALFA-PAPER, or any other repository.
- Generate an App private key.

In repository `yule4kamamchur-ai/ALFA` settings, use the existing main-only Actions environment `shadow-log-solo-delivery` (not a repository-wide secret):

- Add environment variable `ALFA_SHADOW_APP_ID` with the numeric App ID.
- Add environment secret `ALFA_SHADOW_APP_PRIVATE_KEY` with the complete PEM
  private key contents, including BEGIN/END lines.

The workflow uses `actions/create-github-app-token` to mint an installation
token scoped to the one private repository. GitHub installation tokens are
short-lived (normally one hour) and are recreated on each workflow run. The
long-lived private key remains in GitHub Actions Secrets, never in source.

## Validation and rotation

Before any private write, the transport verifies the destination repository
ID, private visibility, and the App installation allow-list. The installation
token must see exactly one repository: ALFA-SHADOW-LOG. The existing Contents
SHA compare-and-swap and immutable readback remain mandatory.

Rotate the App private key by generating a new key, updating the Actions secret,
verifying one successful private write/readback, and only then revoking the old
key. Never paste the PEM or token into ChatGPT, issues, commits, workflow logs,
or public artifacts.

## Current limitation

This change removes the expiring PAT dependency after the owner completes the
one-time App setup. It does not create the GitHub App or set repository
variables/secrets on the owner's behalf. Until those settings exist, the
private Shadow transport must remain fail-closed; the primary PAPER workflow
continues on its existing path.

## History rotation requirement

The current three-record cap is still a deliberate hard stop. Do not remove
that cap by merely increasing the checkpoint size. The next implementation
must archive immutable, compressed receipt segments in the private repository,
verify each archive by digest and readback, then atomically advance the
checkpoint with an archive manifest and bounded hot window. The checkpoint
must retain cumulative account state and chronological cursors; archive
failure must prevent checkpoint advancement, never reset books, and never
discard source records. Enable continuous collection only after this is
covered by offline tests and independent review.
