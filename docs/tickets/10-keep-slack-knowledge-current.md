# 10: Keep Slack knowledge current

**What to build:** Slack sync updates edited threads and attachments and withdraws deleted material.

**Blocked by:** 09: Index Slack attachments.

**Status:** ready-for-agent

- [ ] The connector uses source-specific cursors with safe timestamp overlap and retries.
- [ ] Edits replace claims and embeddings from previous revisions.
- [ ] Periodic reconciliation catches missed updates, deletions, and connector access changes.
- [ ] The portal shows sync progress and recoverable errors.

