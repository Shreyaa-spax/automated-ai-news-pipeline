# Final activation and release checklist

## Review and training

Launch the private reviewer with
`python -m streamlit run src/annotation_app.py --server.address 127.0.0.1`.
Review the reserved holdout first. Choose a binary decision only when the
headline and summary support it; record uncertain when evidence is weak.
Within training, the queue rotates publishers and publication periods and
prioritizes distinct groups with useful descriptions. Training starts with up to 100 distinct stories balanced by archived
suggestions where available, interleaved with unassisted archive articles. Turn hints off to review manually. Held-out
review never loads suggestions. Press 1 for relevant, 0 for irrelevant or
U for uncertain, or click the corresponding decision. Each action saves
immediately. Skip leaves the article unanswered. Disable Unreviewed only
to correct a saved decision. Keyboard shortcuts require a Streamlit build
with button shortcut support (tested with 1.66).

The 20 originally reserved groups were exactly the mathematical minimum.
Ten more groups were reserved as a buffer for uncertain or imbalanced
review. The readiness gate requires at least 100 verified training decisions
with at least 10 per class, plus 10 distinct binary held-out groups per
class. Freeze only after those conditions pass. The standard runner selects
development macro-F1; an exact tie follows the configured model order.
Only the winner is scored against the frozen holdout.

From the project root, run this PowerShell line after the readiness message turns positive.

```powershell
$env:PYTHONPATH='src'; .\venv\Scripts\python.exe -B -m ml.verified_run
```

The command checks the cohorts before freezing, trains the five models,
and saves the winner's local predictions separately under data/ml/runs.
Repeating it with unchanged reviews reuses the existing run. Open ML
intelligence for development and held-out reports. No Neon write occurs.

## Prediction grants and activation

The production writer has the following approved ongoing column grants:

```sql
GRANT INSERT (model_run_id,model_name,model_version,dataset_fingerprint,
  training_sample_count,evaluation_sample_count,random_seed,hyperparameters,
  metrics,artifact_path,run_status,started_at,completed_at)
ON model_runs TO ai_intelligence_writer;
GRANT INSERT (article_id,model_run_id,predicted_label,confidence,
  class_probabilities,predicted_at) ON article_predictions TO ai_intelligence_writer;
GRANT SELECT (model_run_id) ON model_runs TO ai_intelligence_writer;
GRANT SELECT (article_id, model_run_id, prediction_id)
ON article_predictions TO ai_intelligence_writer;
```

Use the table owner to verify any platform-specific identity-sequence
permission against the isolated branch before expanding access. Give a
separate dashboard reader only the specific prediction fields it needs.
There are no annotation, update, delete, or administrative grants here.

After approval, use a trusted manifest from the completed local run, then
preview and execute a bounded backfill with the existing approved writer
environment. The omitted `--apply` defaults to a read-only preview:

```powershell
$env:PYTHONPATH='src'
.\venv\Scripts\python.exe -B -m ml.backfill_predictions '<manifest.json>' --expected-host '<confirmed-direct-host>'
```

Add `--apply` only after approval. Set `NEWSLENS_VALIDATED_MANIFEST` explicitly
for future collection. Existing article/model pairs skip inference on reruns
and a unique database key prevents duplicate predictions. The first saved
prediction for each article/model run remains its historical result.

## Automation and legacy reconciliation

The root workflow keeps the legacy daily schedule and concurrency guard.
The local daily brief adapts ranking using recency, related-article groups,
and publisher balance. It uses only records already collected and exports
a local headline/link summary. It makes no enrichment calls. Browser
extraction and dual-database setup remain with the preserved legacy code:
RSS descriptions, configured source URLs, and one Alembic-managed
production database cover the current operating scope without browser
maintenance or a second database.

The protected GitHub environment `newslens-production` needs exactly one
secret, `DATABASE_URL`, holding the approved direct application-writer URL.
Set `EXPECTED_DB_HOST` to the confirmed production hostname and enable the
repository variable `ENABLE_NEWSLENS_PRODUCTION_COLLECTION=true` only after
publication and activation approval. Never configure the migration owner
or test connection in that environment. A hosted runner must have a
separately reviewed private model-artifact delivery path before enabling
verified predictions there. Raw news, exports, and model artifacts are
not uploaded by this workflow. The existing remote legacy schedule should
be reviewed for overlap before enabling the upgraded schedule.

The dashboard shows local file totals separately from optional cached
production inventory. The 13 local canonical news records and the
10,000 production articles have different scopes because the historical
import preserved local source exports.

## Sampling and evaluation limits

SiliconANGLE and The Decoder account for 9,620 of the 10,000 articles.
The first 100 review candidates cover 17 publishers and 18 publication
months. Half have archived suggestions. This deliberately diverse sample
does not estimate natural class prevalence. The original holdout covers
only four publication months and has limited coverage of the two largest
publishers. Inspect per-split publisher counts in the run manifest before
interpreting scores. Group isolation reduces related-story leakage but
cannot rule out all paraphrases or publisher-specific language effects.
Never select a model by its frozen held-out score. Local inference runs in
batches of at most 256 articles. The selected Decision Tree is active for authorized local collection.

## Initial synchronization checklist

Run the reviewer locally, choose Held-out first and keep hints hidden.
Use 1, 0 or U. Each choice writes an event immediately. The initial
minimum is 20 distinct binary held-out groups (10 per class) and 100
training rows (at least 10 per class). An uncertain response counts
toward neither binary threshold. Review the live deficits before freezing.

The manifest records per-model development fit and final refit seconds,
class counts, publication months, publisher distributions, fingerprints
and confusion matrices. Interpret the small holdout as preliminary.
The local prediction file records input fingerprints, predictions and
a separate list of failures by ID and reason. Resolve failures and rerun
the same command to reuse successful results. Require complete coverage
before production approval.

After review, export the ordered event history to a new private file.

~~~powershell
$env:PYTHONPATH='src'
.\venv\Scripts\python.exe -B -m ml.annotation_workspace data/ml/workspace/annotations.sqlite export-events data/ml/workspace/reviews-v1.json
~~~

Request one approval for the event count and sensitive review fields,
model version, snapshot fingerprint, prediction count, measured payload
size and estimated indexed storage. Use the prediction grants above.
For an approved initial review import only, temporarily grant the writer
the following additional privileges, then revoke them after verification.
The approved initial sync used these grants. They have been revoked.

~~~sql
GRANT INSERT (article_id,label,annotation_role,annotator_id,annotation_notes,
              annotation_guideline_version,created_at),
      SELECT (article_id,annotation_id,label,annotation_role,annotator_id,
              annotation_notes,annotation_guideline_version,created_at)
ON human_annotations TO ai_intelligence_writer;
GRANT INSERT (article_id,annotation_id), SELECT (article_id,annotation_id)
ON current_human_labels TO ai_intelligence_writer;
~~~

Use CollectionRepository.import_initial_reviews(events) within one
repository_scope transaction after verifying endpoint, role and export.
Run it again with the same ordered export and require zero new events.
It accepts only an empty target for those articles or an exact replay.
Divergent histories need manual reconciliation. Never replace pointers
to independently recorded decisions. Verify counts with a read-only
owner session and revoke the temporary column privileges. The existing
prediction backfill registers the selected run on its first nonempty
batch and reuses matching local scores. Repeat bounded runs to zero
remaining, checking foreign keys and the unchanged event count.

Hosted inference requires a separately authorized private delivery step
before collection. Pin a trusted manifest digest outside the artifact,
verify it and the selected joblib hash before loading, match the training
Python and scikit-learn versions and set NEWSLENS_VALIDATED_MANIFEST to
the runner-local file. Never load an untrusted joblib. The current workflow
does not provide private model delivery and keeps hosted inference off.

## Human review checkpoint

Start the local applications from the repository root in separate PowerShell
terminals when they are not already running.

~~~powershell
.\venv\Scripts\python.exe -m streamlit run src/annotation_app.py --server.address 127.0.0.1 --server.port 8501
.\venv\Scripts\python.exe -m streamlit run src/dashboard.py --server.address 127.0.0.1 --server.port 8502
~~~

## Verified run 08c07ca202844c51a95434b0de389932

Of 143 human decisions, 101 binary training labels (55 relevant, 46
irrelevant) and 36 held-out labels qualified. Six uncertain responses
were excluded. The grouped 80/21 development split selected the Decision
Tree by macro-F1 (0.9481). After refitting on 101 rows, it classified
28 of 36 frozen articles correctly across 30 groups. Accuracy was 77.78%,
macro-F1 was 0.7382 and relevant precision, recall and F1 were each
0.6364. The holdout contains no SiliconANGLE articles, although they
account for 65.77% of the corpus. Results are preliminary.

Local inference covered 10,000 articles with zero failures. The model
predicted 6,541 relevant and 3,459 irrelevant, including reviewed rows.
Native probabilities are uncalibrated. Production stores class probabilities and leaves confidence null.

Snapshot 1 contains 11 relevant and 19 irrelevant groups. The confusion
matrix for the winning model was 21 true negatives, four false positives,
four false negatives and seven true positives. The private run directory
contains evaluation_and_coverage.json, reviews-v1.json, local_predictions.json,
the manifest and five model artifacts. The approved sync committed 143 events, 143 initial pointers, one model run
and 10,000 predictions. The ledger and domain table fingerprints matched.
Keep hosted automation off.

## Post-activation checkpoint

The selected run is active in the ignored .env profile under
NEWSLENS_VALIDATED_MANIFEST. Existing variables were preserved. The
entry point loads that setting and gives the process environment precedence.
Local incremental collection still needs its own authorization. To pause
local predictions, remove the manifest setting from both the local profile
and the invoking environment. Existing predictions stay in place.

All 10,000 article identities have exactly one prediction for the approved
run. Replay checks added zero rows. Class totals verified at insertion
were 6,541 relevant and 3,459 irrelevant. All 143 review events match
the original timestamps, roles and decisions. Training and evaluation
views return 101 and 36 binary rows respectively. All six uncertain
events remain visible through current labels outside those binary views.
After the final revoke, the writer retained the 23 column privileges
listed above for model runs and predictions. No sequence or schema grant
was needed. A read-only aggregate backed the dashboard snapshot without
granting the writer access to raw prediction metrics. The detailed model
report uses the verified local manifest.

Measured database size was 43,474,944 bytes, up 3,096,576 bytes.
Validation passed 227 tests with three existing skips. The 11 live tests
used only the confirmed isolated Neon branch. The held-out result is
77.78% accuracy on 36 articles across 30 groups, with no SiliconANGLE
examples. Development accuracy was 95.24% on 21 articles.
