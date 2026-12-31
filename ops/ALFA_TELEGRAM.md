# ALFA PAPER: Telegram (notification-only)

Only confirmed committed public Active PAPER snapshots are consumed. This does not
change MEXC requests, scanner code or workflow, execution, positions, financial
ledger, history, existing notification center, or public state cap.

## Setup / rollback

In ALFA repository Settings → Secrets and variables → Actions, owner creates
`ALFA_TELEGRAM_BOT_TOKEN` and `ALFA_TELEGRAM_CHAT_ID` as repository secrets
(do not put values in code/issues/logs/chat). The approved independent workflow
enables alerts if both exist and repository variable `ALFA_TELEGRAM_ALERTS_ENABLED`
is absent or exactly `true`. Set that variable to `false` for immediate
future-run rollback. Invalid value, absent credentials, or direct module without
explicit true is a full delivery no-op. The original PAPER workflow is
byte-for-byte unchanged: no extra artifact, receipt, secret, or network action
in the market cycle.

After the owner's confirmation of both secrets, the first verified ordinary
source run claims and sends a **single** test. A manual owner-only run of
**ALFA PAPER Telegram notifications** on main uses the same once-only test marker,
never another market scan or duplicate test. A successful Telegram API response
(`test_successful_posts=1`) and receipt in the chat establish delivery, not just
green GitHub Actions.

## Lifecycle and failure model

The independent workflow_run validates trusted native source workflow metadata
and successful ordinary guard/restore/scan/persist jobs. It finds exactly one
published native runtime commit for the source run ID/attempt in a bounded,
fresh public chain, verifies regular blob and direct parent, same ledger/session
and evaluation epoch, then projects public Active PAPER events. Special
reset/candidate/private writer runs and unverifiable or stale snapshots are
excluded; no artifacts are downloaded or executed. The original sole public
hash-receipt lane and protected archive tests are not changed.

Notification state has a separate `alfa-telegram-state` branch with bounded
hash IDs (512), timestamps, cursor, and a once-only test marker; never stores
message contents, bot token or chat ID. The trading ledger is neither written
nor deleted by notification delivery.

Atomic non-force CAS claims each event before POST. Telegram Bot API has no
idempotency key: no retry after ambiguous timeout; a failed claimed delivery
can be lost, but restarting cannot duplicate an uncertain message. Fresh direct
source pairs (15 min) are eligible even if delivered out of order; stale or
ambiguous source proof and failed predecessor state are not reconstructed as
fabricated history. Every POST uses a fixed HTTPS host, 6-second timeout, no
redirects, sanitized count-only logs. No Telegram failure can stop the scanner.
Silent notification flag applies to sends 00:00–07:00 Europe/Kyiv; otherwise
normal sound behavior.

Lifecycle alerts use confirmed fills, real stop changes, freshly confirmed
geometry-based high/critical SL-risk transitions, and actual ledger closures.
Missing evidence is rendered —, never backfilled from present-day context.
BTC direction is explicitly the recorded admission context when no historical
fill receipt exists. Sample progress is current HF BOT closures in evaluation
epoch, not total legacy trades.

Official API: https://core.telegram.org/bots/api (sendMessage, disable_notification).
