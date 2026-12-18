FROM node:24-bookworm-slim AS frontend
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --no-fund
COPY frontend ./frontend
COPY lift_annotations/templates ./lift_annotations/templates
COPY vite.config.js ./
RUN npm run build
FROM python:3.12-slim-bookworm AS application
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 ANNOTATION_ENV=production
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY lift_annotations ./lift_annotations
RUN chmod -R a+rX lift_annotations/dashboard
COPY migrations ./migrations
COPY alembic.ini ./
COPY configuration/admin_editor.json ./configuration/admin_editor.json
COPY --from=frontend /build/lift_annotations/static/dist ./lift_annotations/static/dist
RUN useradd --system --uid 10001 --create-home annotator && mkdir -p instance && chown 10001:10001 instance
USER 10001
RUN for asset in catalogue.json cases.zip annotations.json annotations.zip program_hashes.json evidence_example.json; do \
      test -r "lift_annotations/dashboard/data/$asset" && test -s "lift_annotations/dashboard/data/$asset" || { echo "Missing $asset. Run python -m tools.dashboard.prepare_dataset before building."; exit 1; }; \
    done
RUN python -c "from lift_annotations.dashboard.dataset import load_case_catalogue; assert len(load_case_catalogue()) == 507"
CMD ["python", "-m", "lift_annotations", "serve"]
FROM application AS release
CMD ["python", "-m", "flask", "--app", "lift_annotations", "db-upgrade"]
FROM application AS evidence-web
USER root
COPY requirements-evidence.txt ./
RUN pip install --no-cache-dir -r requirements-evidence.txt
COPY instance/evidence_model ./instance/evidence_model
USER 10001
FROM application AS web
