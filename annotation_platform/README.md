# DeonticBench annotation platform

This web application supports reviewing how formalized rules and case facts align with source text. Annotators can select spans, apply labels, record observations, and review formalizations and verbalizations. The preparation workspace supports editing L4 and s(CASP) drafts, and the application exports review data.

The backend uses Flask and PostgreSQL. The annotation interface uses Recogito. The main application code is in [`lift_annotations/`](lift_annotations/), and the browser code is in [`frontend/`](frontend/).

## Run the local demo

Use Python 3.12, Node.js 22.12 or newer, and Docker Compose. Run these commands from this directory.

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
npm ci
npm run build
python -m lift_annotations configure-local
docker compose up -d --wait postgres
python -m flask --app lift_annotations db-upgrade
python -m flask --app lift_annotations create-user --username reviewer --role annotator
python -m flask --app lift_annotations seed-demo --annotator reviewer
python -m flask --app lift_annotations run --host 127.0.0.1
```

Open [localhost:5000](http://127.0.0.1:5000/) and sign in as `reviewer` with the password you chose. Run `npm test` to run the frontend tests.
