# NewsLens Human Annotation Guide

This guide explains how to label news articles for the NewsLens relevance
classifier. It is the human-facing companion to the code in `src/ml/`. The
**only** accepted label values are defined in `src/ml/labels.py`
(`LABEL_DEFINITIONS`) and must not be extended here.

## 1. The label set (source of truth)

| Value in `relevance_label` | Meaning | Used for training? |
| --- | --- | --- |
| `1` (also accepted: `relevant`, `yes`, `true`) | **Relevant** — the article materially concerns AI, AI products, AI companies/startups, AI research, AI industry developments, AI investment, or AI-related policy. | Yes |
| `0` (also accepted: `irrelevant`, `no`, `false`) | **Irrelevant** — the article does not materially concern the defined AI/business news scope. | Yes |
| `uncertain` (also accepted: `unsure`, `unknown`, `?`) | A human reviewer **cannot confidently decide** from the available information. | No — excluded |
| *(blank / empty)* | Not yet reviewed. | No — excluded |

Rules that follow directly from the code:

- Only `1` and `0` are **training labels**. `uncertain` and blank rows are
  loaded but excluded from training (`src/ml/dataset_loader.py`).
- Use **`uncertain`, never a blank or a guess**, when you cannot decide. A
  wrong confident label is worse than an honest `uncertain`.
- `heuristic_ai_hint`, keyword flags, and any `suggested_*` column are **hints
  only** and are never a label. See sections 8 and 9.

## 2. What counts as Relevant (`1`)

An article is **Relevant** when AI is central to the story, not incidental.

Relevant typically involves one or more of:

- A new or updated AI model, product, or feature (e.g. an LLM release, a
  coding assistant, an AI agent, an inference/API offering).
- An AI company or startup: funding, launches, leadership changes, M&A,
  partnerships, layoffs, or shutdowns.
- AI research: a paper, benchmark, dataset, capability, or safety finding.
- AI industry or market developments: adoption, pricing, competition,
  regulation, policy, or notable enterprise deployments.
- Business-relevant AI analysis that materially concerns AI strategy or the AI
  market (not generic tech commentary).

Example (Relevant):

> "Anthropic raises $2B to scale Claude enterprise deployments"
> "OpenAI ships a new reasoning model with lower API pricing"
> "EU regulators finalise rules for general-purpose AI models"

## 3. What makes an article Not Relevant (`0`)

Label **`0`** when AI is missing, merely name-dropped, or incidental.

Common Not-Relevant cases:

- The article is outside AI entirely: sports, weather, entertainment, general
  politics, personal finance, lifestyle, health (unless an AI system is the
  actual subject).
- "AI" appears only as a buzzword or a one-line aside and the substance is
  something else (e.g. a CEO's general productivity tips that mention ChatGPT
  once).
- Generic technology or gadget coverage with no AI angle (phone reviews,
  broadband rollouts, cybersecurity with no AI component).
- Pure promotions, ads, sponsored posts, and press-release-style marketing
  with no substantive news (see section 6).

Example (Not Relevant):

> "Premier League: late goal seals derby win"
> "Best noise-cancelling headphones for your commute"
> "How to improve your morning routine"

## 4. When to use `uncertain`

Use `uncertain` only when the **available fields are genuinely insufficient**
to decide — do not use it as a substitute for careful reading.

Use `uncertain` when:

- The title and description are too vague or truncated to judge (e.g. "AI
  Weekly Roundup", "Company announces new platform").
- The article is behind a paywall/gated and the summary gives no substance.
- The content is mixed: partly AI, partly unrelated, and you cannot tell which
  dominates.
- The record is ambiguous after re-reading, or there is a legitimate reason two
  careful reviewers could disagree.

Do **not** use `uncertain` when:

- You simply have not read the description yet — read it first.
- You are unsure whether a borderline item is Relevant; decide with a
  documented rule in `annotation_notes` and label it.
- The item is clearly an ad or clearly off-topic — those are `0`.

## 5. Duplicates, syndication, and near-duplicates

The training pipeline de-duplicates by **event, canonical URL, and identical
headline** (`src/ml/dataset_loader.py`). Practical guidance:

- **Same article, same URL** → label it once. Do not create new rows.
- **Syndicated copies** (same story, different publisher/URL) → label **every
  copy consistently** with the same label. Do not mark duplicates as `0` just
  because they repeat; relevance is about content, not novelty.
- **Same event, multiple distinct articles** → label each on its own merits,
  but keep them consistent. If two articles cover the same event they should
  not receive conflicting labels.
- **Re-titled reposts** → treat as the same content; label consistently.
- If a duplicate is genuinely unclear, prefer `uncertain` over inventing a
  disagreement with its sibling.

Duplicates matter because near-identical rows can otherwise leak across the
train/test split. Consistent, duplicate-aware labelling protects evaluation
honesty.

## 6. News vs advertisements, opinion, and promotional content

- **News** (factual, attributable, describes an event) → judge relevance on
  subject matter.
- **Advertisement / sponsored / "partner content"** → **`0`**, even if it is
  about an AI product. Marketing is not AI news.
- **Opinion / editorial / column** → **`0`** when it is opinion *about*
  something else; label **`1`** only if the column's substantive subject is the
  AI market/industry itself (e.g. a well-argued analysis of AI competition).
  When a claim is the writer's opinion rather than a reported development,
  lean `0` unless AI is the actual topic.
- **Generic promotional content** ("Top 10 AI tools", SEO listicles, affiliate
  round-ups, press-release reposts) → **`0`** unless it reports a concrete,
  newsworthy AI development.
- **Vendor blog posts announcing a real product** → **`1`** if it announces a
  substantive product/launch; **`0`** if it is pure marketing with no news.

When unsure whether something is an ad versus news, record your reasoning in
`annotation_notes`.

## 7. Missing titles or descriptions

- If **both** headline and description are empty/whitespace, the record cannot
  be judged from text. Do **not** guess: mark it `uncertain` (or leave blank if
  you are still triaging). Such rows are rejected from training anyway because
  they have no usable text.
- If the **title is present but description is empty**, decide from the title.
  Only fall back to `uncertain` if the title alone is too vague.
- If the **description is present but the title is empty**, decide from the
  description.
- Note the missing field in `annotation_notes` so quality reviews can see why a
  row was hard to judge.
- `article_text` (full body text) is **not** used as model input by default, so
  an empty `article_text` is not by itself a reason for `uncertain`.

## 8. Why keyword matches alone are not evidence

The pipeline keeps a `heuristic_ai_hint` field (keyword-based). It is **not a
label**:

- Keywords produce **false positives**: an article mentioning "AI" or "GPT"
  once may be about something else entirely.
- Keywords produce **false negatives**: a genuine AI-funding story may avoid
  obvious keywords.
- Two short/ambiguous records can share the same keyword hint yet have
  opposite true labels.

Decide from **meaning**, not from whether a keyword appears. If you find
yourself agreeing with the hint without reading, stop and read the text.

## 9. AI-generated suggestions are never verified labels

`annotation_queue_with_suggestions.csv` may contain `suggested_*` columns from
an automated step (AI/LLM or heuristic). Treat these as **unverified hints**:

- A suggestion is **not** a human label and must never be copied into
  `relevance_label` unchecked.
- Only a human reviewer sets the final `1`, `0`, or `uncertain`.
- The provisional-training workflow keeps AI-generated labels in a **separate**
  file (`provisional_training.csv`) and always evaluates them against a human
  held-out set. Provisional labels never masquerade as ground truth, and
  neither should your submitted labels.
- If a suggestion disagrees with your judgement, **your judgement wins** —
  record the disagreement in `annotation_notes`.

## 10. Worked examples

| Headline (abridged) | Label | Why |
| --- | --- | --- |
| "Mistral releases a new open-weight model and API tier" | `1` | Concrete AI product/research development. |
| "Startup raises $50M to build AI agents for hospitals" | `1` | AI startup funding, AI is the subject. |
| "EU Parliament votes on the AI Act amendments" | `1` | AI policy/regulation. |
| "Premier League: late goal seals derby win" | `0` | No AI content at all. |
| "Sponsored: 7 ways our AI platform boosts sales" | `0` | Advertisement, not news. |
| "Why remote work still matters in 2026" | `0` | Off-topic; AI, if mentioned, is incidental. |
| "Tech CEO shares productivity tips, mentions ChatGPT once" | `0` | AI is incidental; underlying subject is not AI. |
| "Company announces new platform" (no other detail) | `uncertain` | Too vague to judge. |
| "AI Weekly Roundup" (no items described) | `uncertain` | Insufficient information. |
| "How AI could reshape software engineering" (opinion) | `uncertain` → decide | If substantive AI-industry analysis, `1`; if generic opinion, `0`. Record the reason. |

## 11. Annotation quality and consistency rules

- **Read before labelling.** Title *and* description, every time.
- **Apply the same rule to the same kind of article.** Consistency beats
  personal taste.
- **Write a short `annotation_notes` reason** for every `uncertain` row and for
  any borderline `0`/`1` call. Notes are reviewed in the label-quality audit.
- **Never leave a row blank "for now"** when you have decided — blank means
  "not yet reviewed", not "I wasn't sure".
- **Never invent a new label value.** Only `1`, `0`, `uncertain`, or blank.
- **Do not let keywords, hints, or AI suggestions make the decision** for you
  (sections 8–9).
- **Duplicates stay consistent** (section 5).
- **Prefer `uncertain` over a confident wrong label.** The model trains on `1`
  and `0` only; a biased wrong label actively harms it.
- **Scale expectation:** a pilot of about 100 labelled articles is the minimum
  before evaluation numbers are quoted; both classes need at least 5 examples
  each, and at least 20 labelled rows overall, before training runs
  (`src/ml/train_classifier.py`).
