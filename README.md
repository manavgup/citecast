# Citecast

An interactive document podcast that turns a set of documents into audio that says only what they support. Listeners can interrupt with a question, and the checked answer becomes part of their own copy.

**Status:** the project starts and its database is being built. There is nothing to play yet.

## Where things are

| Path | What it holds |
| --- | --- |
| [docs/specs](docs/specs) | Engineering specs. This repository is their home |
| [specs/TASKS.md](specs/TASKS.md) | Step-by-step implementation checklist |
| [specs/DISCREPANCIES.md](specs/DISCREPANCIES.md) | Where the specs and wireframes disagree, and what is missing |
| [docs/proofs](docs/proofs) | Results of the two proofs |
| [docs/decisions/log.md](docs/decisions/log.md) | Approved and open decisions |
| [docs/product/product-spec.md](docs/product/product-spec.md) | Dated copy of the product spec |
| [docs/product/implementation-plan.md](docs/product/implementation-plan.md) | Dated copy of the plan |

The product spec and plan are edited in their own documents, not here. Refresh the copies when a phase starts. The wireframes are linked from the product spec; those links open only for people with access.

## Engineering specs

| ID | Spec | Status | Phase |
| --- | --- | --- | --- |
| ES-01 | [Playback](docs/specs/ES-01-playback.md) | Approved, 0.4 | 1 |
| ES-02 | [Playlists and branches](docs/specs/ES-02-playlists-and-branches.md) | Approved, 0.4 | 1 |
| ES-03 | [Speech providers](docs/specs/ES-03-speech-providers.md) | Approved, 0.4 | 1 |
| ES-04 to ES-12 | Written just before their phase | Not started | 2 to 4 |

Read ES-02 first. The other two use its terms.

## What happens next

1. Set up the project and its automatic checks (M2).
2. Build the playlist engine, then the player (M3 to M6).
3. Test the joining method on a locked iPhone before building screens on it (M5.5).

## Start it

You need Docker with Compose 2, and `make`. On a Mac, `xcode-select --install` provides `make`. Ports 3000, 5432 and 8000 must be free.

```bash
make start
```

This starts the web app at <http://localhost:3000>, the API at <http://localhost:8000/ready>, two workers and the database. There is nothing to play yet. Two test people exist, `ana` and `ben`, both with the password `citecast`. `make stop` stops everything and keeps the data.

## Run the checks

You need Python 3.13, [uv](https://docs.astral.sh/uv/), Node.js 22 or later, and Docker for the database.

```bash
make setup
make check
```

The tests use their own database, `citecast_test`, and empty it. They do not touch the one that `make start` uses.

Every pull request runs the same checks, plus a security scan and a clean start. "All checks" passes only when each of them does.

## Working rules

- Every requirement has an ID and a test. IDs are never reused.
- The version of a spec on `main` is the approved one.
- `main` changes only through a pull request, including for the owner (D21).
- Each open task has a GitHub issue, and its pull request closes it.
- Pull requests name the requirement IDs they meet, and are [proved and reviewed](docs/review.md) before a merge.
- A person approves every merge. An agent may write code but may not approve it.
- Use public documents only, until models and hosting are approved for internal ones.
- Numbers for speed and quality are targets until a test in this repository measures them.
