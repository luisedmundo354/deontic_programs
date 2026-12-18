# Heroku deployment and operations

Run these commands from the `annotation_platform` directory. Before building
either image, [prepare the public USCIS dashboard data](README.md#prepare-the-public-data).
The image build checks for all six assets. Test the public root, a program and
a reviewed case in addition to the database health check.

The following rollout notes document previous releases of the application.
Release v17 used migration `0006`. It added the compact Highlights table
and cleared the approved mock judgments. The source package and all 99 formal code drafts
were preserved. Use the upgrade section below for subsequent releases of
this existing app. The numbered first-deployment sections describe a fresh
installation.

The earlier v16 preparation release was checked with dedicated QA access,
retired after verification.
Original source text, saved decisions, unit definitions, code references, and
the signing key are preserved. Superseded passages remain available for inspection.
Hosted checks cover rule
numbering, the single unit save, read-only references, Inclusion row saves,
exports, authentication, code-save API checks, and mobile admin layouts.
The Units tab uses **Open code** for the selected unit's editable L4 and s(CASP)
drafts, each with an independent Save button. Verbalization remains read-only,
with one disabled **Verbalize** button per language. The rule heading opens its
definitions. Original reference modules remain separately labeled and read-only.
The reviewed passage-combination upgrade adds schema `0005`. It retains the
original 80 imported passages and applies the separately reviewed curation
manifest after the application release. Ten combinations supersede 28 original
working entries, producing 62 current passages. Every combination starts with
one full-passage unit; original definitions remain available for inspection.

## Upgrading the existing app after local review

This release updates the existing Cedar container app, its one Basic web dyno,
and its attached Essential-0 PostgreSQL 17 database. It creates no new Heroku
instance or add-on. Gunicorn remains one worker with four threads. Migration
`0004` restricts inclusion decisions to Included/Excluded. Migration `0005` adds
nullable supersession and curation metadata. Those preparation upgrades retained
the existing accounts, assignments, and judgments.
Real research data is uploaded separately through the admin UI, not baked into
the image. Unit drafts are editable and save independently per language;
original references and history are read-only. Verbalization generation remains deferred.

### Annotation workspace cutover to 0006

After local review, use the existing web and release targets for the workspace
upgrade. Migration `0006` clears the previously approved mock review rows,
span highlights, and submission/reopening events. Affected active assignments
return to Assigned. Review items and their source text, representations, code,
and preparation records stay in the database.

Confirm that the saved judgments at cutover are within the mock reset. Compare
protected record fingerprints before and after the release. Close stale review
tabs and pause hosted traffic during the cutover so the old form cannot save
against the reset. Keep the normal verified database backup for operational
recovery. The downgrade refuses to run while any judgment exists because
reapplying `0006` would clear judgments saved under `0005`.

After release, check the schema version, the reset counts, and preservation of
the review items and preparation data. Reopen traffic and check the health
endpoint and the collapsed Highlights panel. Users can mark contradictions in
either pane and link them before submitting a review.

These commands are the upgrade procedure for the reviewed admin simplification
and subsequent releases. Run each block in order
and stop on errors. Keep your existing signing key and database.

Back up and download privately before releasing:

~~~bash
ANNOTATION_APP=deonticbench-annotations
umask 077
heroku pg:backups --app "$ANNOTATION_APP"
heroku pg:backups:capture --app "$ANNOTATION_APP"
heroku pg:backups:download --app "$ANNOTATION_APP" --output "instance/pre-upgrade-$(date -u +%Y%m%dT%H%M%SZ).dump"
~~~

Check backup completion before proceeding. Retain a private copy outside this
workstation. Heroku's retention policy may replace an older manual backup;
preserve any backup you still need before capture. Avoid printing signed backup
URLs or unfiltered configuration/release details.

Build both images from the reviewed code (the required manifest flags are
intentional):

~~~bash
docker buildx build --platform linux/amd64 --provenance=false --sbom=false --output type=docker,oci-mediatypes=false --target web --tag deonticbench-annotations-web:local .
docker buildx build --platform linux/amd64 --provenance=false --sbom=false --output type=docker,oci-mediatypes=false --target release --tag deonticbench-annotations-release:local .
~~~

Publish both targets and release them together:

~~~bash
heroku container:login
docker tag deonticbench-annotations-web:local "registry.heroku.com/$ANNOTATION_APP/web"
docker tag deonticbench-annotations-release:local "registry.heroku.com/$ANNOTATION_APP/release"
docker push "registry.heroku.com/$ANNOTATION_APP/web"
docker push "registry.heroku.com/$ANNOTATION_APP/release"
heroku container:release web release --app "$ANNOTATION_APP"
heroku releases --num 3 --app "$ANNOTATION_APP"
heroku ps --app "$ANNOTATION_APP"
curl --fail https://deonticbench-annotations-314d9e7e9dc2.herokuapp.com/health
~~~

The release target applies pending migrations before the new web image serves.
For the earlier passage-combination upgrade, apply the approved combination manifest separately, using the
dry-run and transactional command documented in [PREPARATION.md](PREPARATION.md#reviewed-passage-combinations).
The schema upgrade alone does not combine research records. Historical audit
values are retained. Downgrading `0005` refuses to discard existing combinations.
Confirm a successful release and healthy web process. Container release phase
and manifest requirements follow
[Heroku's container deployment documentation](https://devcenter.heroku.com/articles/container-registry-and-runtime).
Backup commands follow [PGBackups](https://devcenter.heroku.com/articles/heroku-postgres-backups).

Then sign in to the hosted app with your existing administrator:

1. Open **Rules** and confirm the existing package has 62 current passages after
   the approved combinations. The 80 original passages remain in provenance/export.
2. Confirm document-based rule numbers, source references, source editions, and
   existing unit definitions are preserved.
3. Open a Red/Black Zone rule and inspect its original references in both
   languages. In **Units**, **Open code** opens the selected unit's editor.
4. Use dedicated temporary QA content to check **Save L4**, **Save s(CASP)**,
   readonly outputs, disabled **Verbalize**, history, and preparation export.
   The separate **Save all units** action retains boundaries/inclusion behavior.
   Annotation recruitment remains a later step.

An ordinary upgrade retains the existing package; do not reimport or reset it.
For a fresh installation, upload `instance/lift-preparation-v1.json` through
**Rules → Import a rule package** after creating the administrator.

The source exporter and future evidence versions are documented in
[PREPARATION.md](PREPARATION.md#exporting-and-importing-evidence). Do not create
another app/database, reset an existing database, reseed accounts, or rotate
credentials for this ordinary upgrade. If a release fails, inspect the release
status and app logs before retrying; do not automatically downgrade populated
preparation tables.

### Factual case pilot

Release a factual case only after the local block has a screened selection
and the selected Draft has a saved verifier judgment. Follow the existing
backup and two-image release procedure and verify migration `0007` and
`/health`. Then run the publication command from the research project root,
using the selected case ID.

~~~bash
conda run -n calibration_env --no-capture-output python -m deonticbench2.lift_case_pilot publish lift-temporal-001
~~~

Publication copies the saved case and judgment as a Draft. An identical prior
copy is safe to retry. A conflicting hosted case is preserved and reported.
For the pool, run publication once per reviewed case ID and verify all 30
hosted Drafts against their local content and judgments. Use the existing
administrator account to review them on **Cases** and mark each case Ready
when appropriate.

### AAO evidence scoring

Migration `0011` adds Supported links to the existing 30-case AAO inference review.
The evidence scorer runs in the optional `evidence-web` image. Export the pinned
weights from a build environment with PyTorch, Transformers, ONNX, and ONNX Runtime.

~~~bash
python -m tools.export_aao_nli instance/evidence_model
docker buildx build --platform linux/amd64 --provenance=false --sbom=false \
  --output type=docker,oci-mediatypes=false --target evidence-web \
  --tag deonticbench-annotations-web:local .
~~~

Release that image with the usual `release` image. Benchmark the packaged scorer
on a one-off Basic dyno before enabling it for reviewers.

~~~bash
heroku run --exit-code --no-tty --no-notify --size basic --app deonticbench-annotations -- \
  python -m lift_annotations.evidence_benchmark --model-directory instance/evidence_model --memory-mib 512
~~~

Heroku ties one-off dyno sizes to the app's tier. A Standard-2X benchmark
with `--memory-mib 1024` requires moving the app to the Standard tier first.
[Heroku one-off dyno sizes](https://devcenter.heroku.com/articles/one-off-dynos#one-off-dyno-size)

Set `ANNOTATION_EVIDENCE_MODEL_DIRECTORY=/app/instance/evidence_model` after the
web dyno tier passes. Supported links are available independently of this setting.

## Proposed resources

| Resource | Configuration |
| --- | --- |
| Application | deonticbench-annotations, or another available name |
| Platform | Cedar generation, container stack, US Common Runtime |
| Web | One Basic dyno: 512 MB RAM, shared CPU, $7/month |
| Server | Python 3.12, Gunicorn: one worker, four threads |
| Database | Heroku Postgres 17, Essential-0: 1 GB storage, 20 connections, $5/month |
| Images | Separate web and release targets from the same Dockerfile/application layers |
| Baseline cost | About $12/month, plus any applicable tax and short-lived one-off dyno usage |

The web dyno serves the UI and API; the managed database stores accounts,
assignments, judgments, and audit history. No GPU or separate worker is needed
for the annotation platform. The initial configuration is for a small pilot;
we have not benchmarked a maximum annotator count.

Prices and platform support were checked on 2026-11-03:
[Heroku dyno specifications](https://devcenter.heroku.com/articles/dyno-sizes),
[Heroku pricing](https://www.heroku.com/pricing/), and
[Postgres plans](https://devcenter.heroku.com/articles/heroku-postgres-plans).

Heroku's container deployment path uses Cedar and requires linux/amd64 images
with Docker Image Manifest V2, Schema 2. The installed CLI supports
`heroku create --stack container`; it does not have a `--generation` flag.
The container stack selects the compatible Cedar runtime.
See [Container Registry and Runtime](https://devcenter.heroku.com/articles/container-registry-and-runtime).

## 1. Build the images

Both local tags were built and checked during preparation. Rebuild after changing
application code, dependencies, or assets. These flags produce the required
architecture and Docker manifest, without an OCI attestation index:

~~~bash
docker buildx build --platform linux/amd64 --provenance=false --sbom=false --output type=docker,oci-mediatypes=false --target web --tag deonticbench-annotations-web:local .
docker buildx build --platform linux/amd64 --provenance=false --sbom=false --output type=docker,oci-mediatypes=false --target release --tag deonticbench-annotations-release:local .
docker image inspect deonticbench-annotations-web:local --format '{{.Os}}/{{.Architecture}} user={{.Config.User}} manifest={{.Descriptor.mediaType}}'
docker image inspect deonticbench-annotations-release:local --format '{{.Os}}/{{.Architecture}} user={{.Config.User}} manifest={{.Descriptor.mediaType}}'
~~~

Expected: linux/amd64, user10001, and
`application/vnd.docker.distribution.manifest.v2+json`. The image includes built
assets and the six prepared demo items. Local .env files, database dumps,
accounts, saved judgments, research data, node_modules, and tests are excluded.

The runtime image defaults to production. It uses the Heroku DATABASE_URL with
SSL required and ANNOTATION_SECRET_KEY for signed sessions. Production cookies
are Secure/HttpOnly/SameSite=Lax. The app trusts one router's forwarded protocol
and redirects HTTP to HTTPS. Do not expose this production setup behind a proxy
that leaves client-supplied X-Forwarded-Proto headers unchanged.
See [Heroku's HTTPS guidance](https://help.heroku.com/J2R1S4T8/can-heroku-force-an-application-to-use-ssl-tls).

## 2. Create the app and database

Run one block at a time and stop on errors. Set ANNOTATION_APP to the name you
want before running the creation command. Names are globally unique; a read-only
lookup does not reserve one. An existing app is not created or overwritten by
these preparation instructions.

~~~bash
ANNOTATION_APP=deonticbench-annotations
heroku login
heroku container:login
heroku create "$ANNOTATION_APP" --stack container --region us --no-remote
heroku apps:info --app "$ANNOTATION_APP"
heroku addons:create heroku-postgresql:essential-0 --app "$ANNOTATION_APP" --wait -- --version=17
heroku pg:wait --app "$ANNOTATION_APP"
~~~

The add-on command starts database billing. It attaches DATABASE_URL automatically.
Keep its generated connection string private. Confirm the app uses the container
stack before continuing. If the name is unavailable, choose a new value for
ANNOTATION_APP and repeat the creation command with that name.

Version17 matches the local database and the backup/restore tools verified here.
Heroku currently defaults to18 and also supports17; this command deliberately
selects17. Check the version again before future restoration drills and use
pg_restore from the dump's major version or newer if the service has upgraded.
See [provisioning version selection](https://devcenter.heroku.com/articles/provisioning-heroku-postgres)
and [version support](https://devcenter.heroku.com/articles/heroku-postgres-version-support).

## 3. Set production configuration

Generate a fresh signing key in your terminal. Do not reuse the local .env or
paste credentials into chat. The variable is task-specific and is cleared after
uploading; command output is suppressed to avoid printing the key.

~~~bash
ANNOTATION_SESSION_SECRET="$(conda run -n calibration_env --no-capture-output python -c 'import secrets; print(secrets.token_urlsafe(48))')"
heroku config:set ANNOTATION_ENV=production ANNOTATION_SECRET_KEY="$ANNOTATION_SESSION_SECRET" --app "$ANNOTATION_APP" > /dev/null
unset ANNOTATION_SESSION_SECRET
~~~

Keep the signing key stable across routine releases; changing it signs users out.
The app reads the add-on's DATABASE_URL and normalizes the psycopg driver and SSL
settings itself. Do not replace it with the workstation's database URL.

## 4. Publish and release the tested images

~~~bash
docker tag deonticbench-annotations-web:local "registry.heroku.com/$ANNOTATION_APP/web"
docker tag deonticbench-annotations-release:local "registry.heroku.com/$ANNOTATION_APP/release"
docker push "registry.heroku.com/$ANNOTATION_APP/web"
docker push "registry.heroku.com/$ANNOTATION_APP/release"
heroku container:release web release --app "$ANNOTATION_APP"
heroku ps:scale web=1:basic --app "$ANNOTATION_APP"
heroku releases --num 3 --app "$ANNOTATION_APP"
heroku ps --app "$ANNOTATION_APP"
~~~

Release both process types together. The release image runs Alembic migrations;
only a successful release should serve the new web version. Confirm the web
formation shows exactly one Basic dyno after scaling. A release/bootstrap dyno
runs briefly and can incur prorated usage beyond the $12 monthly baseline.
Use the release-history command above for status checks. Raw release-detail and
config-var output can include live credentials; filter it before sharing logs.

The release image intentionally omits curl. Migration output is available in
application logs; streaming release output is not guaranteed for a curl-free
image. If a release fails, inspect its status and logs before retrying:

~~~bash
heroku logs --num 100 --app "$ANNOTATION_APP"
~~~

## 5. Seed prepared examples and create the hosted admin

The hosted database starts empty. Local account passwords, QA users, and
annotations are not copied. The seed command creates the same two demo documents
and six manual prepared pairs, without creating accounts or generating
verbalizations.

~~~bash
heroku run --app "$ANNOTATION_APP" --size basic 'python -m flask --app lift_annotations seed-demo'
heroku run --app "$ANNOTATION_APP" --size basic 'python -m flask --app lift_annotations create-user --username admin --role admin'
heroku open --app "$ANNOTATION_APP"
~~~

The second command prompts privately for the hosted password twice. Sign in as
admin, create annotators through People, and assign items through Assignments.
Use a different username if admin already exists. These commands do not upload
the research catalogue or define annotation units.

## 6. Verify the hosted application

Read the actual Web URL from `heroku apps:info` rather than constructing a domain.
Check its /health endpoint returns200 and /login loads its bundled CSS/JavaScript.
Check HTTP redirects to HTTPS, sign in, make a draft, reload it, submit it, reopen
it from admin, and inspect both export formats.

Keep a note of the test assignment. Restart only this app's web dyno, then reload
the saved review and confirm its exact highlights, comments, and rating remain:

~~~bash
heroku ps:restart web --app "$ANNOTATION_APP"
heroku logs --num 100 --app "$ANNOTATION_APP"
heroku pg:info --app "$ANNOTATION_APP"
~~~

The image filesystem is ephemeral; all annotation state must remain in Postgres.
Exports are admin downloads, not files written to the dyno filesystem.

## 7. Configure and verify backups

~~~bash
heroku pg:backups:schedule DATABASE_URL --at '03:00 America/New_York' --app "$ANNOTATION_APP"
heroku pg:backups:schedules --app "$ANNOTATION_APP"
heroku pg:backups:capture --app "$ANNOTATION_APP"
heroku pg:backups --app "$ANNOTATION_APP"
umask 077
ANNOTATION_BACKUP="instance/heroku-$(date -u +%Y%m%dT%H%M%SZ).dump"
heroku pg:backups:download --app "$ANNOTATION_APP" --output "$ANNOTATION_BACKUP"
test -s "$ANNOTATION_BACKUP"
~~~

Essential scheduled retention is seven daily backups and one weekly backup.
Schedules do not notify you of failures, so inspect backup status regularly.
Keep a private off-platform copy and test restoration after deployment.
See [Heroku PGBackups](https://devcenter.heroku.com/articles/heroku-postgres-backups).

For a restoration drill, restore only into a newly created verification database
inside this application's local PostgreSQL service. Never target the live
annotation database. The local preparation already tested this method with a
local dump; repeat it with the downloaded hosted dump after deployment.

~~~bash
docker compose up -d --wait postgres
ANNOTATION_RESTORE_DB="deonticbench_annotations_restore_$(date -u +%Y%m%dT%H%M%SZ)"
docker compose exec -T postgres sh -c 'createdb --username="$POSTGRES_USER" "$1"' restore-check "$ANNOTATION_RESTORE_DB"
docker compose exec -T postgres sh -c 'pg_restore --username="$POSTGRES_USER" --dbname="$1" --no-owner --no-privileges --exit-on-error' restore-check "$ANNOTATION_RESTORE_DB" < "$ANNOTATION_BACKUP"
docker compose exec -T postgres sh -c 'psql --username="$POSTGRES_USER" --dbname="$1" -c "SELECT count(*) AS saved_reviews FROM reviews;"' restore-check "$ANNOTATION_RESTORE_DB"
~~~

Check the restored schema, account/item/review counts, and the saved review's
highlights/rating against your exported fixture before removing the verification
database. Once verification is complete, remove only the newly created drill
database and keep the backup file:

~~~bash
docker compose exec -T postgres sh -c 'dropdb --username="$POSTGRES_USER" "$1"' restore-check "$ANNOTATION_RESTORE_DB"
~~~

## Later releases

Build and test both images, capture a backup, then repeat the image tag/push and
web+release commands using the existing app and database. Do not recreate the app,
provision another database, regenerate the signing key, or seed again routinely.
Keep schema migrations compatible with the still-running version during releases.
A code rollback does not reverse database migrations.

Container base tags are maintained upstream. Rebuild deliberately for base-image
security updates and rerun the relevant checks; Heroku does not maintain custom
Docker base layers for you.
