# Release and hosted collection checklist

The target is [Shreyaa-spax/automated-ai-news-pipeline](https://github.com/Shreyaa-spax/automated-ai-news-pipeline). Take a new checkout from its reviewed main tip after publication approval. Use the exact file allowlist and compare the final tree and blob hashes before pushing a draft pull request. Keep the current local checkout for private data, models and history.

## Publication

1. Confirm main still points to the audited commit. Create the review branch from that commit in the separate checkout.
2. Stage explicit paths in the approved logical groups. Remove only the reviewed legacy paths from the proposed tip. The prior crawler, ranking, browser extraction, source reports and dual-database automation remain reachable in the existing ancestry. The upgraded crawler, publisher-balanced brief, retries and transactional provenance cover the compatible behavior.
3. Run the clean-tree checks and rescan the exact staged files. Confirm the remote main is an ancestor and the private local history is absent from the review branch.
4. Push the review branch and open a draft PR against main. Verify PR head, base, file list, CI and dormant production gate. Review and merge require separate authorization. If the review branch needs work, push corrective commits or close the draft. If a merged release needs rollback, use a reviewed revert.
5. To align future local development after publication, create a clean checkout from the reviewed public tip and point it at private workspace paths through local environment variables. Keep the original checkout as the source for private assets and historical reproduction.

## Hosted activation

The upgraded workflow runs at 06:00 UTC (11:30 AM IST). Its validation path runs offline checks. Its collection job uses read-only GitHub token permissions, timeouts, a single concurrency group, a database target guard and the collector's bounded retries. It discovers recent records, validates schemas and uses transactional upserts. Resource protection relies on bounded cadence, incremental records and pre-run usage checks. The workflow does not automatically enforce a cumulative Neon budget.

The existing daily-news workflow has the same schedule and uses the legacy root entry point with optional enrichment and dual database settings. Retire its schedule in the reviewed change before enabling the new gate.

After separate activation approval, verify or create protected environment `newslens-production`. Store the dedicated application writer URL as its `DATABASE_URL` secret. Configure `EXPECTED_DB_HOST` and set the repository variable `ENABLE_NEWSLENS_PRODUCTION_COLLECTION` only during approved activation. Check Neon limits and usage before the controlled run, use the workflow dispatch collection mode, then verify writes, idempotency, provenance and logs. Disable the gate if checks fail.

Hosted inference stays disabled in the current workflow. For a future approved rollout on a GitHub-hosted runner, put the selected model and a minimal manifest in a separately approved private repository and pin the revision and artifact hashes. Use a narrowly scoped, read-only secret limited to that repository. Download only those files into the runner's temporary directory, validate digest and compatible Python and scikit-learn versions, then set `NEWSLENS_VALIDATED_MANIFEST`. Never print or upload the private files. Test the private delivery path before activation. GitHub environment secrets have a 48 KB limit. The selected artifact alone is approximately 193 KB. Keep it outside the public candidate.
