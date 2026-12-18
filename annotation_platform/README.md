# EntailLab

We used EntailLab in DeonticBench to compare source texts with extracted facts
and verbalized rules. The application runs on Flask and uses Recogito for
passage annotation.

Local development uses the Conda environment `calibration_env`. The application
has its own PostgreSQL database on `127.0.0.1:5434`. The research catalogue
runs on port 5433.

The interface uses Basecoat 1.1 (Vega) and Tailwind CSS 4 through Vite, with
native forms and existing JavaScript controllers. Shared Jinja primitives live
in `lift_annotations/templates/ui.html`; shared theme, layout, and page styles live in
`frontend/styles/`. All styles compile into the existing `annotation.css` asset.
Tailwind scans application templates and frontend JavaScript explicitly; Docker
copies both into its frontend build stage. No CDN or Basecoat JavaScript is used.

The [hosted application](https://deonticbench-annotations-314d9e7e9dc2.herokuapp.com/)
supports two review workflows. In the USCIS-AAO workspace, reviewers compare a
complete appeal decision with the facts supplied at inference, optionally rank
candidate evidence, link passages, and assess whether the case supports a
single disposition. The [public export](../data/uscis_received_fact_review/uscis_aao_annotations.json)
contains the 30 completed reviews.

For LIFT, administrators define rule units, edit their L4 and s(CASP) code,
and assign source–representation pairs for review. See the
[preparation guide](PREPARATION.md) and [deployment guide](DEPLOYMENT.md).
Native development uses Flask. Docker runs the Gunicorn application and
the database migration release process.

## USCIS Dashboard

The [public dashboard](https://deonticbench-annotations-314d9e7e9dc2.herokuapp.com/) explores 507 decisions in [DeonticBench v2](https://huggingface.co/datasets/gydou/DeonticBench/tree/v2.0/uscis-aao) (CC BY 4.0). The [paper](https://arxiv.org/html/2604.04443v2#A4.SS1) describes extraction and validation. The 30 human-reviewed entailment annotations are available in the explorer. [EntailLab](https://deonticbench-annotations-314d9e7e9dc2.herokuapp.com/entaillab) provides the workspace sign-in link.

### Prepare the public data

From this directory, run these commands once before starting Flask, running the tests or building the Docker image. The preparation script uses the published review export in the repository and downloads two checksum-pinned Parquet files. It creates a read-only snapshot in `lift_annotations/dashboard/data/`. Regenerate it before building a new release.

~~~bash
conda run -n calibration_env python -m pip install -r tools/dashboard/requirements.txt
conda run -n calibration_env python -m tools.dashboard.prepare_dataset
~~~

The checked-in link map contains verified USCIS decision PDFs. Pass `--refresh-links` to recheck them. The NLI demonstration uses saved FineCat scores. To reproduce those scores, configure the existing evidence model as described in [deployment](DEPLOYMENT.md#AAO-evidence-scoring), run `python -m tools.dashboard.prepare_evidence_example` and rebuild the snapshot.

### Verify reference programs

Each public program runs in a fresh browser worker with [SWI-Prolog WebAssembly](https://github.com/SWI-Prolog/npm-swipl-wasm). The runner checks the case ID and exact source hash, limits the program to 128 lines and 8 KiB, and terminates execution after five seconds. Only the released programs and fixed queries are available. The displayed checks repeat the predicates reached by the common decision rule. The release contains no user-editable program endpoint.

To verify the full set, use SWI-Prolog and a running local dashboard. The browser test also needs the Node `playwright` package and its Chromium installation.

~~~bash
node tools/dashboard/verify_browser.cjs http://127.0.0.1:5000 instance/browser-results.json
conda run -n calibration_env python -m tools.dashboard.verify_programs --browser-results instance/browser-results.json
~~~

## First local setup

From this directory, for a fresh setup only. These packages are already installed
on the current workstation; do not rerun installation during daily startup.

~~~bash
conda run -n calibration_env --no-capture-output python -m pip install -r requirements-dev.txt
npm ci
npm run build
conda run -n calibration_env --no-capture-output python -m lift_annotations configure-local
docker compose up -d --wait postgres
conda run -n calibration_env --no-capture-output python -m flask --app lift_annotations db-upgrade
~~~

Configuration is written privately to this directory's ignored `.env`.
Rerunning configuration preserves it. Never copy the research `.env` here.
Keep `.env` and the PostgreSQL volume: the file contains the local database
credentials and the session-signing key. Do not recreate either to fix a login.

## Daily development

Start this application's database, then the native Flask server:

~~~bash
docker compose up -d --wait postgres
conda run -n calibration_env --no-capture-output python -m flask --app lift_annotations run --debug --no-debugger --host 127.0.0.1 --port 5000
~~~

Open http://127.0.0.1:5000. Keep an existing preview running if port5000 is already
occupied by this application. For frontend changes, use a second terminal:

~~~bash
npm run watch
~~~

Flask reloads Python/template changes; the watcher rebuilds JavaScript/CSS. Stop
either foreground command with Ctrl+C. The interactive debugger stays disabled.
Dependency installation, migrations, and demo seeding are not daily startup steps.

When a schema migration is added, apply it explicitly before using the new code:

~~~bash
conda run -n calibration_env --no-capture-output python -m flask --app lift_annotations db-upgrade
~~~

For status and logs:

~~~bash
curl --fail http://127.0.0.1:5000/health
docker compose ps
docker compose logs --tail 100 postgres
~~~

Native Flask logs appear in its terminal. Stop the database with
`docker compose stop postgres` only when its local clients are finished. This
preserves the volume. Do not run `docker compose down --volumes` during routine
development; it deletes the annotation database.

## Review this checkpoint with your own account

Create an annotator only if you do not already have one, then assign the prepared
demo items if needed:

~~~bash
conda run -n calibration_env --no-capture-output python -m flask --app lift_annotations create-user --username reviewer --role annotator
conda run -n calibration_env --no-capture-output python -m flask --app lift_annotations seed-demo --annotator reviewer
~~~

The first command prompts twice for a password (at least 12 characters).
Then sign in as `reviewer`. Repeating the seed command preserves reviews and
does not duplicate assignments. Use another username if that account already
exists; use the same name in both commands.

### Compare and mark LIFT rules

Choose **Missing**, **Incorrect**, or **Contradictory** in **Original rule**.
Choose **Unsupported** or **Contradictory** in **Representation**. Select the
words that show the issue. The **Highlights** table opens on selection and can
be collapsed to give both texts more space. Click an excerpt in the table to
jump to its exact span. Use **Details** to see the passage and **Add note** to
open its note editor.

To record a contradiction, highlight both conflicting passages as
**Contradictory**. Open **Details** on either highlight and choose the opposite
passage under **Link counterpart**. You can save a draft while a span shows
**Needs counterpart**. Link it before submitting. Leave supported passages
unmarked and give an overall quality rating even if there are no highlights.
Submitted reviews are read-only until an administrator reopens them.

### Upgrade an existing local preview to 0006

Migration `0006` is the one-time reset of the existing mock judgments. Close
old review tabs and run the local `db-upgrade` command above before opening the
redesigned workspace. It clears saved mock ratings, comments, highlights, and
submission/reopening history. Affected active assignments return to the queue.
Documents, review items, assignments, rules, units, sources, formal code, and
verbalizations remain available for review.

## Administration

Create your own administrator in your terminal; existing accounts are not
automatically promoted. Choose a different username if `admin` already exists.

~~~bash
conda run -n calibration_env --no-capture-output python -m flask --app lift_annotations create-user --username admin --role admin
~~~

Enter the password privately at the prompts, then sign in at
http://127.0.0.1:5000/admin. Admin accounts open the progress page after login.
The **Annotator workspace** button opens their own assigned work.
Creating an account in a terminal does not switch an existing browser session.
If `/admin` says administrator access is required, open **My documents**, click
**Sign out**, then sign in with the admin username and password.

- **Cases** opens synthetic factual cases. Edit the narrative, question, or
  reference answer and click **Save**. Edits return the case to Draft and
  preserve the last verifier judgment. Use **Mark Ready** for saved content and
  **Return to Draft** to reopen it.
- **People:** create accounts, change roles, and deactivate/reactivate access.
  Deactivation retains all judgments. You cannot demote/deactivate your own admin
  account, and the project must retain an active administrator.
- **Assignments:** choose a whole document OR individual included items, choose
  active reviewers, and fill the target of distinct reviewers per item (default
  two). Existing coverage counts toward the target; raising it adds work and
  lowering it does not withdraw existing assignments. New assignments are
  balanced by pending workload. Inactive accounts' submissions count toward
  coverage, while their unfinished work does not. Repeating an action does not
  duplicate assignments. An insufficient reviewer pool rejects the whole batch.
- **Inspect review:** read saved text highlights, notes, linked counterparts,
  ratings, and history. Reopen a submitted review to let its annotator edit again;
  the previous submission remains in the audit history. Defer, withdraw, or restore
  assignments without deleting drafts or submissions.
- **Inclusion:** include or exclude an item. Excluding requires a
  reason and removes the item from annotator queues and active progress counts.
  Re-including restores access to existing assignments; nothing is reset.
  Items are grouped by document in a compact table. Each row has its own decision,
  one-row resizable reason field, and inline Save decision button. Expanded details
  retain the original text and representation.
- **Exports:** JSON contains all prepared items, account identities, assignments,
  current judgments, span offsets, content hashes, and audit snapshots of previous
  submissions/reopenings and admin decisions. CSV has one row per assignment,
  including inactive/withdrawn/excluded work, ratings, and issue counts. A
  `has_submission` column distinguishes retained submissions from unfinished work.
  Passwords and password hashes are omitted. Formula-like CSV text is prefixed
  with an apostrophe for spreadsheet use; JSON preserves the original strings.

Each download uses one read-only, repeatable database snapshot. JSON's
`schema_version` is 1; `exported_at` and record timestamps use UTC. Audit history
preserves submissions and explicit admin actions; autosave revisions identify the
current draft, rather than storing a copy of every keystroke.

The step 5 migration makes the audit assignment reference optional so that user
and inclusion changes can be recorded. It preserves existing records. Downgrading
is refused if general audit events would be lost.

### LIFT factual case pilot

Apply the annotation migration from this directory with the usual
`flask --app lift_annotations db-upgrade` command in `calibration_env`.
Run the following from the research project root. Use an unused case ID for
each block. The generator reads `OPENROUTER_API` from the research project's
`.env` and saves four attempts under `data/lift-case-blocks/<case_id>`.

~~~bash
conda run -n calibration_env --no-capture-output python -m deonticbench2.lift_case_pilot generate lift-temporal-001
~~~

Use `generate lift-yes-001 --require-yes` to request an unambiguous Yes
answer when balancing the pool. This appends the Yes instruction to the
generation prompt.

Assess all four numbered candidates against the block's saved rule packet.
Check that the question is unambiguous, the cited rules apply, and the facts
are sufficient and consistent with the proposed Yes or No answer. Consistent
background details and elapsed times are allowed. Record an `assessments`
array with one object per candidate, each with
`candidate` (1–4), `qualifies` (boolean), and `reason` (text). In the same
JSON document set `selected` to the best qualifying candidate number, or
`null` when every candidate fails.

~~~bash
conda run -n calibration_env --no-capture-output python -m deonticbench2.lift_case_pilot screen lift-temporal-001 --assessments screening-input.json
conda run -n calibration_env --no-capture-output python -m deonticbench2.lift_case_pilot review lift-temporal-001
~~~

The review command requires a selected candidate. It saves one Draft and uses
a workstation Codex session signed in with ChatGPT to review the case against
the block's exact rule packet. Blocks with no selection receive no review.
For the 30-case pool, keep generating new blocks until 30 Drafts have saved
judgments. Add `--rerun` to explicitly replace the
judgment for an existing local case. Use `--heroku` to review a saved hosted
case using the same locally recorded block.

## Tests and validation

Database tests use only `deonticbench_annotations_test` on the application's
port 5434. They refuse a development or research database name before resets.
Create the dedicated test database once if setting up a fresh checkout:

~~~bash
docker compose exec -T postgres sh -c 'createdb --username="$POSTGRES_USER" deonticbench_annotations_test'
conda run -n calibration_env --no-capture-output python -m pytest -q
npm test
npm run build
docker compose config --quiet
docker build --check --target web .
~~~

The database creation command is a one-time action; if the test database already
exists, proceed to pytest. Tests reset only their dedicated test database.

The browser check at this checkpoint verified real text selection in both panes,
contradiction pairs and notes across reloads, Unicode offsets after emoji, overlapping
highlights, submission without issues, cannot-assess validation, failed-save
recovery, stale-tab protection, mobile layout, and persistence across a server
restart. Temporary QA accounts are not created by `seed-demo`.

## Container deployment preparation

The multi-stage Dockerfile builds frontend assets, then shares a pinned Python
application layer between `web` and `release` targets. Both runtime images use
the non-root account10001. Build them with the exact linux/amd64 and Docker
manifest commands in [DEPLOYMENT.md](DEPLOYMENT.md#1-build-the-images).

Run the production application image locally, alongside native Flask:

~~~bash
docker compose up -d --wait postgres
docker compose --profile container run --rm -T --no-deps migrate
ANNOTATION_WEB_PORT=5001 docker compose --profile container up -d --wait --no-build --pull never app
curl --fail http://127.0.0.1:5001/health
docker compose logs --tail 100 app
~~~

The image runs Gunicorn on its runtime PORT5000; the port override maps it to
localhost:5001. Native Flask remains on5000. Compose deliberately uses development
configuration for local HTTP and the local database without TLS. The same image's
production defaults enforce HTTPS, Secure cookies, and database SSL on Heroku.
All changes made through either local server use the same annotation database.
The migration service exits after applying pending migrations.

Stop only the container web server with `docker compose --profile container stop app`.
After code/dependency/asset changes, rebuild both images and recreate app with the
same startup command. These images embed their code; Flask's auto-reloader and the
asset watcher apply to native development only. Heroku publishing/release commands
are prepared in [DEPLOYMENT.md](DEPLOYMENT.md) and require a separate deployment action.

Public fixtures and frontend assets are included in the web image. Local credentials, database contents, and saved drafts stay outside it.

## Local backups and deliberate updates

Capture a private database backup before schema or dependency changes:

~~~bash
umask 077
ANNOTATION_BACKUP="instance/annotations-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker compose exec -T postgres sh -c 'pg_dump --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" --format=custom --no-owner --no-privileges' > "$ANNOTATION_BACKUP"
test -s "$ANNOTATION_BACKUP"
~~~

Retain the exact backup filename and keep a private copy outside this workstation
when the data matters. JSON/CSV downloads are useful research exports; a database
dump also preserves account hashes and the complete schema. Treat dumps as private.

Python dependencies are pinned in `requirements.txt`; test-only additions are in
`requirements-dev.txt`. Frontend versions and transitive dependencies are recorded
in `package.json` and `package-lock.json`. Update deliberately, review the changes,
then run the relevant tests and rebuild assets/images. Do not broadly upgrade the
shared research environment or edit installed dependency code.

## Frontend organization

The frontend uses Jinja, native HTML controls, vanilla JavaScript, and Recogito.
Vite bundles the assets. No additional UI framework is required.

- `frontend/style.css` imports shared base/components and the login, documents,
  review, and admin styles from `frontend/styles/`. Each page keeps its responsive rules.
- `lift_annotations/templates/macros.html` shares the annotation-pane and
  progress-bar markup.
- The review page's native HTML templates define issue-card and empty-state
  markup. JavaScript clones them and fills user text with safe DOM properties.
- `frontend/highlighting.js` shares exact offset conversion and read-only admin
  highlight rendering with the annotator workspace. Admin routes, mutations, and
  exports live in `lift_annotations/admin.py`, `admin_actions.py`, and `exports.py`.
- Keep source files normally formatted and below 800 lines. Use shared classes
  for repeated components and keep page-specific layout rules with their pages.
- Preserve the exact contents of annotation text elements when editing templates.
