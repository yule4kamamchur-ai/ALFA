# ALFA PAPER: Telegram (notification-only)

Only confirmed committed public Active PAPER snapshots are consumed. This does not
change MEXC requests, scanner code, execution, positions, financial ledger,
history, existing notification center, or the public state cap.

## Setup / rollback

In ALFA repository Settings → Secrets and variables → Actions, owner creates
`ALFA_TELEGRAM_BOT_TOKEN` and `ALFA_TELEGRAM_CHAT_ID` as repository secrets
(do not put values in code/issues/logs/chat). The approved workflow enables
alerts if both exist and repository variable `ALFA_TELEGRAM_ALERTS_ENABLED`
is absent or exactly `true`. Set that variable to `false` for immediate
future-run rollback. Invalid value, absent credentials, or direct module
without explicit true are no-op. The PAPER job receives only a boolean
credentials-ready value in its post-persist receipt step, never actual
credentials. The independent workflow performs the check again.

After both secrets are present, the owner can run **ALFA PAPER Telegram
notifications → Run workflow** on main once. Manual dispatch is a test only,
owner-bound, not a market scan. The dedup state claims the test exactly once.
A successful Telegram API response (log counts) and receipt in the chat prove
delivery, not merely green GitHub Actions.

## Lifecycle and failure model

The PAPER workflow pins a hash-only receipt only after trusted ordinary main
persist, with no alert API call. The independent workflow_run validates the
source run, exact direct runtime parent and blob hash. It excludes candidate,
reset, Shadow/off-scope work. Notification state has a separate
`alfa-telegram-state` branch with bounded hash IDs (512), timestamps, cursor,
and a one-time test marker; never stores message contents, bot token or chat ID.
The source ledger is neither written nor deleted by notification delivery.

Atomic non-force CAS claims each event before POST. Telegram Bot API has no
idempotency key: no retry after ambiguous timeout; a failed claimed delivery
can be lost, but restarting cannot duplicate an uncertain message. Fresh direct
receipts (15 min) are eligible even if delivered out of order; stale receipts and
failed/unverifiable predecessor state are not reconstructed as fabricated
history. Every send uses a fixed HTTPS host, 6-second timeout, no redirects,
sanitized count-only logs. No Telegram failure can stop the scanner. Silent
notification flag applies to sends 00:00–07:00 Europe/Kyiv. Outside those hours
normal sound behavior is used.

Lifecycle alerts are confirmed fills, real stop changes, freshly confirmed
geometry-based high/critical SL-risk transitions, and actual ledger closures.
Missing evidence is rendered —, never backfilled from present-day context.
BTC direction is explicitly the recorded admission context when no historical
fill receipt exists. Sample progress is current HF BOT closures in evaluation
epoch, not total legacy trades.

Official API: https://core.telegram.org/bots/api (sendMessage, disable_notification).
