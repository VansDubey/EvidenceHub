# EvidenceHub frontend

## Run locally

Use Node.js with npm, then run these commands from `frontend/`:

```sh
npm install
npm run dev
```

The app uses MSW fixtures by default (`VITE_USE_MOCKS=true`). The API client reads `VITE_API_BASE_URL` from the environment, but live API calls are disabled in this mock-only build. See `.env.example` for the local environment template.

## Mock sign-ins

| Username | Password | Role |
| --- | --- | --- |
| `user` | `mock-password` | User |
| `approver` | `mock-password` | Approver |

These are frontend mock accounts. MSW assigns the approver role when the username is `approver`; it does not authenticate against a real service. The login form requires a non-empty password.

## Test and build

```sh
npm run lint
npm test
npm run build
```

`npm test` runs the complete Vitest suite once. `npm run build` creates the Vite production bundle.

## Known limitations and verification list

The front-end brief was unavailable during implementation. The items below are placeholders, synthetic fixtures, temporary copy, or implementation assumptions that still need comparison with the brief. No browser check below is marked passed.

### Data and wording to verify

- **Overview KPI figures** (53,200 unique articles; 53,303 topic associations; 95.6% abstract coverage; 50,847 unique articles with an abstract; 5 topics) and topic article counts are supplied figures and are kept as given. Confirm their labels and presentation against the brief.
- **Synthetic trends:** yearly series for 2021–2025 for each topic, unknown-year counts (90, 70, 120, 4, and 12 by topic; 296 total). These are illustrative, not observed results, and are labelled “Synthetic data”. Verify whether the brief specifies another display or values.
- **Synthetic MeSH frequencies:** generic terms “MeSH term A”, “MeSH term B”, and “MeSH term C” with illustrative counts for all five topics. They are labelled “Synthetic data”. Verify their intended presentation and values.
- **Topic fixture details:** topic names and article counts are the supplied figures; `[Topic description]` remains placeholder text.
- **Article fixture:** `[Article title]`, `[Journal]`, `[id]` PMID, `[Publication type]`, `[Author]`, `[Abstract section]`, `[Abstract text]`, and `[MeSH term]` are placeholders. Publication date/year and DOI are absent; date precision is `unknown`. The explorer also repeats the single placeholder record on page two to exercise pagination. Article links are labelled unavailable for placeholder records.
- **Quality fixture:** `[Quality check]`, `[placeholder]` checked/passed/failed/last-run fields, and `placeholder` status. The screen labels these as “Placeholder quality results”; no actual quality outcome is asserted.
- **Dossiers:** all four status examples (draft, pending approval, approved, rejected) use placeholder IDs, titles, summaries, notes, PMIDs, users, timestamps, traces, and audit fields. Citation IDs are mock fixture values, not retrieved real records.
- **Chat:** `[Research question]`, `[Assistant answer]`, `[Question]`, `[id]`, `[Retrieval tool]`, `[Search input]`, and `[Retrieved source placeholder]` are mock placeholders. Source/citation details and generated dossier details are not real evidence.
- **Temporary dossier empty-state copy:** “No contradicting evidence was retrieved for this dossier.” is kept in a named constant with a TODO to verify against the brief. Other dossier empty-state wording (no supporting evidence, no citation records, no evidence notes, and no audit events) also needs checking.
- **Temporary chat not-found copy:** “No supporting sources were found in the embedded sample of 8,000 abstracts.” is kept in a named constant with a TODO to verify against the brief. Chat empty, error, pending, and created-dossier messages are also implementation copy to verify.
- **Other UI copy:** article, topic, quality, trace, and audit empty/error messages; the unknown-date tag; and quality placeholder wording should be checked against the brief.
- **Responsive assumptions:** bottom navigation switches at 760px; article and chat mobile treatments switch at 600px; KPI grid changes at 980px. These breakpoints are implementation choices because the brief was unavailable.

### Browser checks

The browser review was stopped by the physical Escape key during Computer Use. It was not retried. The following are **not done** and need manual browser verification: horizontal page overflow, touch target size, chart label readability, visible focus, accessible names, and labelled inputs at both 375px and 1280px for every screen below. The ~700px check from the earlier F6 request was also not done.

| Screen | 375px | ~700px | 1280px |
| --- | --- | --- | --- |
| Login | Not done | Not done | Not done |
| Overview | Not done | Not done | Not done |
| Articles | Not done | Not done | Not done |
| Chat | Not done | Not done | Not done |
| Dossiers list | Not done | Not done | Not done |
| Dossier detail | Not done | Not done | Not done |
| Quality | Not done | Not done | Not done |
| 403 | Not done | Not done | Not done |
| 404 | Not done | Not done | Not done |

Automated tests cover route/auth behavior, the topic overview, article exploration, dossier interactions, chat behaviors, and DataState loading/empty/error states. Automated tests do not replace the browser checks above.
