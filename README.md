# Citecast

An interactive document podcast that turns a set of documents into audio that says only what they support. Listeners can interrupt with a question, and the checked answer becomes part of their own copy.

**Status:** you can listen to a hand-written episode with local AI voices, ask one of a few prepared questions and hear the answer in your own copy. Scripts and answers are not written by AI yet.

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
| ES-01 | [Playback](docs/specs/ES-01-playback.md) | Approved, 0.5 | 1 |
| ES-02 | [Playlists and branches](docs/specs/ES-02-playlists-and-branches.md) | Approved, 0.6 | 1 |
| ES-03 | [Speech providers](docs/specs/ES-03-speech-providers.md) | Approved, 0.5 | 1 |
| ES-04 to ES-12 | Written just before their phase | Not started | 2 to 4 |

Read ES-02 first. The other two use its terms.

## What happens next

1. Finish the live events and new versions (M3.10 and M3.13).
2. Finish the speech service and the player (M4 to M6).
3. Test the player on a locked iPhone (M5.5).

## Start it

You need Docker with Compose 2, and `make`. On a Mac, `xcode-select --install` provides `make`. Ports 3000, 5432 and 8000 must be free.

```bash
make voices   # once, about 350 MB. Without it, the hosts are test tones
make start
```

This starts the web app at <http://localhost:3000>, the API at <http://localhost:8000/ready>, two workers and the database. Making the audio takes a few minutes the first time, and each episode appears when it is ready. Two test people exist, `ana` and `ben`, both with the password `citecast`. `make stop` stops everything and keeps the data.

To use your own document and language model, see [Try your own document](docs/try-your-own-document.md).

### Without Docker

On a Mac or Linux, with no administrator rights. You need [uv](https://docs.astral.sh/uv/), Node.js 22 or later, and `make`. Ports 3000, 8000 and 55432 must be free.

```bash
make voices        # once, about 350 MB
make start-local   # stays open; Ctrl-C stops everything
```

The database comes from an npm package and ffmpeg from a Python package, so both download programs. If your company's computer blocks them, ask its IT team for the approved way. All data stays in `.local/`, and only your own computer can open the app. Behind a company proxy with its own certificate, set `HTTPS_PROXY`, `SSL_CERT_FILE` and `NODE_EXTRA_CA_CERTS` first. Do not start the Docker version at the same time.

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
