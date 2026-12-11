# [Project Title]

> UsefulBI Pre-Onboarding Engineering Challenge 2027 · Assignment ID: `[UBI-EC27-NN]` · Candidate: `[Name]`

## 1. Overview
[Two or three sentences: business problem, users and what the application does.]

## 2. Architecture
![Architecture](docs/architecture.png)

| Tier | Technology | Folder |
|---|---|---|
| Presentation | [React or Angular] | `frontend/` |
| Application | FastAPI, PostgreSQL | `backend/` |
| Data & AI | [PySpark / pandas], [LLM via Ollama], [pgvector], [LangGraph] | `pipelines/`, `ai/` |
| DevOps | Docker, Docker Compose, GitHub Actions | `infra/`, `.github/workflows/` |

## 3. Features
- [ ] FR-M01 – [requirement]
- [ ] FR-M02 – [requirement]

## 4. Datasets
| Dataset | Source URL | Licence | Downloaded on | Volume |
|---|---|---|---|---|
| [name] | [url] | [licence] | [date] | [rows] |

Synthetic data: `python pipelines/generate_synthetic.py --seed 42`

## 5. Prerequisites
- Docker and Docker Compose
- Ollama with model `[model name]` (`ollama pull [model]`)
- Optional: Databricks Free Edition or AWS account (see section 9)

## 6. Configuration
Copy `.env.example` to `.env` and set values. **Never commit `.env`.**

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection |
| `JWT_SECRET` | Token signing secret |
| `LLM_PROVIDER` / `LLM_MODEL` | `ollama` by default |

## 7. Run locally
```bash
docker compose up --build
# frontend: http://localhost:[port]  ·  API docs: http://localhost:[port]/docs
docker compose run --rm pipeline python run_pipeline.py --all
```

## 8. Tests and CI
```bash
docker compose run --rm backend pytest --cov
```
CI: `.github/workflows/ci.yml` runs lint, tests and Docker builds on every push and pull request.

## 9. Deployment
[Local deployment steps verified on a clean clone. Optional cloud deployment steps.]

## 10. RAG evaluation results
| Metric | Result |
|---|---|
| Questions (unanswerable) | [15 (3)] |
| Retrieval hit rate @k | [ ] |
| Answer correctness | [ ] |

## 11. Screenshots
[Add screenshots in `docs/screenshots/`.]

## 12. Acknowledgements and AI assistance
[External code, datasets, articles and AI tools used, and what for.]

## 13. Known limitations
[ ]
