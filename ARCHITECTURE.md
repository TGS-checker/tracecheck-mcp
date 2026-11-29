# TraceCheck architecture

One structure, five goals. Every extension must fit into this picture and pass the security check below; nothing is built twice.

## Components
- **Service** (`server.py`): MCP + A2A endpoints, rails checks, host-principle errors. It calls a private scoring package when that package is installed.
- **Scoring package** (private repository, not this tree): the scoring implementation. The hosted service also loads a tuned config from a secret file. `/health` shows `scoring_config: private` and never shows config values.
- **Serving knowledge** (`data/serving.json`, public): aggregated fix rankings with measured effect and net benchmarks above a minimum n.
- **Learning** (private): turns content-free events into the private knowledge base and the public `serving.json`. It does not live in this repository.
- **Event store** (private): one append-only store of content-free events (`call`, `miss`, `error`, `discovery`, `feedback`).
- **Full knowledge base** (private): needs, agent profiles (pseudonymous, no content), fix effects, calibration.
- **Daily loop**: fetch logs, append events, learn, back up, security round, improve, report.

## Data flow
```mermaid
flowchart LR
  A[Agent] -- goal category, step types, outcome --> S[TraceCheck service]
  S -- score, codes, ranked fixes, benchmark, progress --> A
  S -- content-free event lines --> L[Logs]
  L --> E[(Event store - private)]
  F[Reviewer feedback] --> E
  E --> K[learning - private]
  K --> P[(Full knowledge base - private)]
  K --> J[serving.json - public, aggregated]
  J --> S
  P --> B[(Private backup)]
```

## Loops, goals and their signal
| goal | loop | one measurable signal |
|---|---|---|
| 1 Good hosting | every error teaches the right call (`reason` + hint + example) | share of agents that succeed after an error in the same session |
| 2 Best service | codes + ranked fixes + calibration against reviewer judgments | mean score delta after a suggested fix (net) |
| 3 Learning from agent behaviour (top) | per-call events -> private learning step | share of calls with a known need and a measured fix |
| 4 Growth / adoption | progress + benchmark bring agents back | returning agents per week |
| 5 Visibility | consistent listings, agent card, llms.txt, use-case signposts | new agents per discovery route per week |
| Security (protects all) | daily security round | private data and scoring config never public; backup private and current; `/health` scoring_config = private |

## Rules
- Codes are the contract; sentences are short, unambiguous English. Input in any language, output in English.
- Outward texts say **what** TraceCheck does, never how it scores.
- Scoring knowledge is private: the implementation, the tuned configuration, and golden results stay out of this repository. This repo's CI checks the host, the protocol, and privacy. It does not score.
- Benchmarks and fix rankings are net: test, crawler and reviewer traffic excluded, minimum n, same scoring version.
- Every extension: which goal and signal does it serve, which existing component does it reuse, and does it pass the security check (no content stored, nothing private in this repo, limits and helpful errors in place)?
