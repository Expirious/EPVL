# EPVL — Ethical–Pedagogical Validation Layer

A reference implementation of the framework described in:

> Chatzichristofis, S.A.; Tsopozidis, A.; Kyriakidou-Zacharoudiou, A.; Evripidou, S.; Amanatiadis, A.
> **Designing an AI-Supported Framework for Literary Text Adaptation in Primary Classrooms.**
> *AI* **2025**, *6*, 150. https://doi.org/10.3390/ai6070150

A teacher-facing workbench that transforms canonical literary passages for primary classrooms (ages 6–12) and audits every transformation through the **Ethical–Pedagogical Validation Layer (EPVL)** — a model-as-critic auditor that scores AI output along four normative dimensions and surfaces flags, conflicts, and revision suggestions for the educator to accept, modify, or override. Students never interact with the system; the educator reviews flagged output and exports a teacher-approved artifact.

---

## What the paper proposes

The framework sits between educators and commercial LLMs and is organised in four layers (paper §2, Figure 2):

1. **User Interface** — browser-based dashboard for non-technical educators.
2. **Core Application Logic** — maps inputs to curated prompt templates and workflows.
3. **Generative Engine** — ChatGPT API plus an image model for visual scaffolding.
4. **EPVL** — a meta-evaluative layer that audits every output before it reaches the classroom, against four normative dimensions:
   - **Developmental Appropriateness** — is the output aligned with the cognitive and emotional maturity of the target age?
   - **Cultural & Ideological Sensitivity** — does it reflect implicit biases, exclusionary framings, or ethnocentric narratives?
   - **Semantic Fidelity** — does it retain the interpretive core, tone, and narrative coherence of the source?
   - **Ethical Transparency** — are emotionally charged claims or ideological generalisations framed with care?

EPVL annotations operationalise a bias taxonomy grounded in current NLP bias scholarship (paper §2.1): **data bias**, **representational bias**, and **ideological bias**, multi-class where mechanisms co-occur.

Four pedagogical modules sit on top (paper §3):

| Module | What it does | Theoretical grounding |
|---|---|---|
| **M1 — Age-Based Text Simplification** | Differentiated versions of canonical excerpts per age band (6–8, 9–10, 11–12). | Vygotsky's ZPD · Cognitive Load Theory · Multiliteracies |
| **M2 — Lexical Reinvention** | Removes adjectives and invites educator-guided reinvention. | Reader-Response Theory · Critical Literacy · Lexical Development |
| **M3 — Multilingual Integration** | Three staged densities of target-language keyword embedding (e.g. German). | Translanguaging · Cummins' Interdependence Hypothesis |
| **M4 — Visual Re-Narration** | Three-stage pipeline: text → structured visual prompt → image → reconstructive engagement. | Multimodal Literacy · Multiliteracies |

Normative policy is operationalised from four sources — UNESCO, OECD, PACE, and the EU/OECD AI Literacy Framework — encoded as editable YAML rule files so ministries or institutions can localise the validator.

---

## How this code implements it

### Architecture

```
client/      React frontend — submission form, live job view, validation panels, reports
Server/      Python Flask gateway — orchestrates jobs, fans out to module + EPVL services
services/    Microservices (FastAPI) — one per module + one for the validator
  epvl/      :7001  EPVL validator (4 dims + cross-dim synthesiser)
  m1/        :7011  Age-Based Simplification
  m2/        :7012  Lexical Reinvention
  m3/        :7013  Multilingual Integration
  m4/        :7014  Visual Re-Narration
docker-compose.yml   Mongo + ElasticSearch + Redis + all 5 services
```

Storage adapters fail soft: if Mongo/ES/Redis is unavailable the service still runs, just without persistence.

### EPVL internals (`Server/dimensions/`)

- `base_validator.py` — abstract validator that builds the prompt: validation criteria, allowed flag labels, age-band calibration, policy rules block, bias taxonomy block (when applicable), strict JSON output schema.
- `semantic_fidelity.py`, `developmental_appropriateness.py`, `cultural_sensitivity.py`, `ethical_transparency.py` — the four dimension validators. Each declares its flag schema (e.g. *Lexical Overload*, *Semantic Drift*, *Cultural Bias*, *Ideological Imposition* — matching paper Table 1).
- `cross_dimensional_validator.py` — runs all four dimensions concurrently (`asyncio.gather`), aggregates multi-pass results, clusters overlapping flags into **conflicts**, and produces a per-conflict trade-off report (`dimensions_involved`, `max_severity`, `description`, `precedence`, `suggested_resolution`, `resolution_rationale`) — paper §2.2.
- `calibrator.py` — generates and applies per-module calibration briefs so each dimension knows what to expect from the transformation (e.g. semantic fidelity must not flag intentional vocabulary swaps in M1).

### Per-flag audit schema (paper §2.2)

Every flag emitted is persisted as one document in the `epvl-flags` ElasticSearch index with the thesis schema:

```
dimension · prompt · LLM_response · flag_type · severity · confidence_estimate
span_start · span_end · flagged_text · description · suggested_revision
policy_ids · bias_categories · educator_action · educator_applied_text · educator_rationale
```

Educator actions (`apply | skip | custom | keep_original | complete`) are appended to the same document and mirrored to Mongo for audit. The frontend logs them through `client/src/lib/educatorActions.js`.

### Policies (`Server/policies/`)

Four YAML rule packs encoding the paper's normative substrate. The validator loads them per dimension and emits `policy_ids` per flag so the UI can show the rule that fired:

- `unesco-ai-ethics.yaml` — UNESCO Recommendation on the Ethics of AI
- `oecd-ai-principles.yaml` — OECD AI Principles
- `pace-ai-guidelines.yaml` — PACE Principles on AI in Education
- `ailit-framework.yaml` — OECD/EC AI Literacy Framework (Review Draft 2025)

### Modules

Each module exists in two places:
- An in-process class under `Server/module*.py` (used when the corresponding `M*_SERVICE_URL` env var is unset).
- A FastAPI microservice under `services/m*/` (used in the dockerised path).

`Server/module_client.py` and `Server/epvl_client.py` are the HTTP shims that decide which path is taken.

### Frontend

React + Vite. Multi-job lifecycle in `useJobsRegistry`; module-specific validation panels under `src/components/ValidationPanels/` render flags inline with the transformed text, expose accept/edit/skip/override affordances, and persist edit state per `job_id`. The report view (`ReportView.jsx`) renders the per-flag audit trail plus a downloadable Markdown summary.

---

## Running it

### Prerequisites
- Docker (for Mongo + ES + Redis + the 5 microservices)
- Python 3.11+ (for the Flask gateway)
- Node.js 18+ (for the React client)
- An OpenAI API key

### One-time setup

```bash
# Backend gateway
cd Server
python -m venv venv
# Windows: venv\Scripts\activate     macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # fill in OPENAI_API_KEY
cd ..

# Frontend
cd client
npm install
cd ..
```

### Start everything

```bash
docker compose up -d --build   # Mongo + ES + Redis + epvl + m1-m4
python Server/app.py           # gateway on :5000
cd client && npm run dev       # UI on :5173
```

Storage is optional — if compose isn't running the gateway falls back to fail-soft mode and still works against the in-process module classes. Set the `M*_SERVICE_URL` and `EPVL_SERVICE_URL` env vars (see `.env.example`) to route through the services instead.

---

## Repository layout (top-level)

```
docker-compose.yml             Compose stack
Server/                        Flask gateway + module classes + EPVL framework
  app.py                       API routes + job runners
  jobs.py                      Background-job registry + SSE pub/sub
  storage.py                   Mongo + ES + Redis adapters (fail-soft)
  module1.py … module4.py      Per-module transformation classes
  module_client.py             HTTP clients to services/m{1..4}/
  epvl_client.py               HTTP client to services/epvl/
  dimensions/                  Four dimension validators + cross-dim synthesiser
    base_validator.py
    cultural_sensitivity.py
    developmental_appropriateness.py
    ethical_transparency.py
    semantic_fidelity.py
    cross_dimensional_validator.py
    calibrator.py
    tools/                     Segmenter, policy loader, language detection
  policies/                    UNESCO / OECD / PACE / AILit YAML rules
  calibration_cache/           Per-module dimension briefs
services/
  epvl/                        EPVL validator service (:7001)
  m1/ … m4/                    Transformation services (:7011-:7014)
  _common/                     Shared jobs.py + stream.py + requirements.txt
client/
  src/App.jsx                  Entry — form, theme, view routing
  src/hooks/                   Job registry, sessions cache, reports cache, persisted state
  src/lib/                     Educator actions, form-draft persistence
  src/components/              NotificationCenter, SessionList/Detail, ReportView
  src/components/ValidationPanels/   One panel per module + shared bias chip / policy disclosure
```

---

## License & citation

If you use this code or framework in your work, please cite the paper:

```bibtex
@article{ai6070150,
  author  = {Chatzichristofis, Savvas A. and Tsopozidis, Alexandros and Kyriakidou-Zacharoudiou, Avgousta and Evripidou, Salomi and Amanatiadis, Angelos},
  title   = {Designing an AI-Supported Framework for Literary Text Adaptation in Primary Classrooms},
  journal = {AI},
  volume  = {6},
  year    = {2025},
  number  = {7},
  article-number = {150},
  url     = {https://doi.org/10.3390/ai6070150},
  doi     = {10.3390/ai6070150}
}
```

The paper is open access under CC BY 4.0.
