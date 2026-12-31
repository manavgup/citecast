# Try your own document

This is for one person on one laptop, also behind a company proxy. Your documents, questions and podcasts stay on the laptop. Text leaves it for one reason only: to be read by the language model that you set below.

**Use only documents that may be sent to that model.** If you are not sure, start with a public one. Nobody has reviewed what the model writes.

## 1. What you need

| Needed | Why | Without administrator rights |
| --- | --- | --- |
| Docker with Compose 2.17 or later, running | It runs the app | Usually comes from your company's software list. We cannot install it for you |
| `git` and `make` | To fetch and start the app | On a Mac both come with the command line tools, if they are not there yet |
| [uv](https://docs.astral.sh/uv/) | Only to fetch the voices | Installs into your home folder |
| About 10 GB of disk space, and 8 GB of memory for Docker | An estimate. We have not measured it on a Mac | |

Ports 3000, 5432 and 8000 must be free.

**What needs the network, once:**

| What | From |
| --- | --- |
| The base images | `docker.io`, `ghcr.io` |
| System, Python and web packages | `deb.debian.org`, `pypi.org`, `files.pythonhosted.org`, `github.com` with its download addresses, `registry.npmjs.org` |
| The voices, about 350 MB | `github.com` with its download addresses |

After that, only calls to your model use the network. If your company has its own mirror of these places, this version cannot be pointed at it by a setting. Tell us which one is refused.

## 2. Behind a company proxy

Skip this if `docker pull python:3.13-slim` works and your company does not use its own certificate.

1. **Images.** Docker itself fetches them, so set the proxy in Docker's own settings, under Resources, Proxies. On a Mac it uses the certificates in your keychain.
2. **Packages and model calls.** In the terminal where you start the app:

   ```bash
   export HTTPS_PROXY=http://proxy.example.com:8080 HTTP_PROXY=http://proxy.example.com:8080
   export NO_PROXY=localhost,127.0.0.1
   ```

   If the proxy runs on your laptop, write `host.docker.internal` in place of `localhost` or `127.0.0.1`, because the app runs inside Docker.
3. **The company's certificate.** Export the root certificate from Keychain Access as a `.pem` or `.cer` file. It must be text that starts with `-----BEGIN CERTIFICATE-----`. If it is not, change it with `openssl x509 -inform der -in company.cer -out company.crt`. If there is more than one, put them one after the other in the same file. Save it as `certificates/company.crt`. Git ignores it. The images are then built with it.
4. In step 3 below, also set `MODEL_CA_FILE=/certificates/company.crt`.

A proxy that asks for a Windows or Kerberos sign-in does not work directly. You then need a small local proxy that your company allows.

## 3. Set your model

```bash
cp .env.example .env
```

Open `.env` in an editor. Git ignores this file. Never paste the key into a chat, an issue or a commit.

| Setting | What to write |
| --- | --- |
| `MODEL_PROVIDER` | `openai_compatible`. Use `fake` to try the app with canned replies and no network |
| `MODEL_ADDRESS` | The full address, up to and including `/chat/completions` |
| `MODEL_NAME` | The model's name, as the service calls it |
| `MODEL_KEY` | Your key, in single quotes |
| `MODEL_KEY_HEADER`, `MODEL_KEY_PREFIX` | Leave them for `Authorization: Bearer KEY`. For `api-key: KEY`, write `api-key`, and nothing after `MODEL_KEY_PREFIX=` |
| `MODEL_QUERY` | Only if the address needs more, such as `api-version=...` |
| `MODEL_HEADERS` | Only if the service needs more headers: `'{"Name": "value"}'` |
| `MODEL_JSON` | `false` if the service does not know `response_format`. The app then asks for JSON in words, and checks it just as strictly |
| `MODEL_TIMEOUT` | Seconds for one reply. Try 120 if a slow model is cut off |

The `EMBEDDING_` lines are the same for a model that helps search by meaning. Leave them alone at first. Search then uses words only. If you set one later, add your files again, and the app makes what is missing.

Then ask the model one tiny question:

```bash
make model-check
```

The first time, it also builds the app. That can take several minutes. It never prints the key. It ends with one of these:

| It says | What to do |
| --- | --- |
| "... works. Text from documents will be sent there." | Go on |
| "No language model is set" | `MODEL_PROVIDER` is still `none` |
| "Could not reach ..." | Check the address, and that the VPN is on. Docker sometimes needs a restart after the VPN connects |
| "The proxy refused to connect ..." | The proxy does not allow that address. If the model is inside your network, add its host name to `NO_PROXY` |
| "The certificate of ... is not trusted" | Part 2, points 3 and 4 |
| "... refused the key" | Wrong or expired key, or the wrong header. Look at `MODEL_KEY_HEADER` and `MODEL_KEY_PREFIX` |
| "... does not know this model" | Check `MODEL_NAME`, and that the address is complete |
| "... did not answer in JSON" | Something else answered, such as a sign-in page. Check the address |
| "The model did not reply in the form ..." | Try `MODEL_JSON=false`. If that does not help, this model may be too small for the task |

## 4. Start it

```bash
make voices   # once, about 350 MB. Without it, the hosts are test tones
make start
```

Open <http://localhost:3000> and sign in as `ana` with the password `citecast`. Only your own laptop can reach these addresses. Making the audio of the two sample episodes comes first and keeps the laptop busy for some minutes.

After a change in `.env`, run `make start` again. `make stop` stops everything and keeps your data. To delete all of it, documents too, run `docker compose down --volumes`.

## 5. What to try

1. Add one document of 5 to 20 pages with real text: PDF, Word, PowerPoint, Markdown or plain text. A scan has no text to read.
2. Look at its state. "Part read" lists the pages that could not be read.
3. Make a podcast from it, and check a few lines against their sources.
4. Ask a question that the document answers, then one that it does not. The second should say that it is not covered.
5. Look for what matters most: a wrong number, a missing "unless", or a sentence that the source does not support.

**What we know is weak**

- A chart or table in a PDF is read as loose words and numbers. A number may sit under the wrong title, so check those lines first. Word and PowerPoint tables keep their titles.
- Text in pictures, and in Word text boxes, is not read. A slide that is mostly a picture is listed as missing.
- The prompts have never met a real model. They were built and tested with canned replies, so your first run is the first real test.

## 6. If something goes wrong

Send us:

- The step you were at, and what the screen said
- What `make model-check` says, with your company's address taken out
- `docker compose logs --tail 100 api worker-live worker-background`. We keep names, text, questions and keys out of our own log lines, but read it before you send it
- The kind of document and its number of pages

**Do not send** the document, its name, text from it, `.env`, the key or your certificate.

## 7. What was tested, and what was not

Tested on Linux: each error in part 3 against a small server on the same machine, a proxy that passes calls on, a certificate from a private authority, and every setting reaching the app through `compose.yaml`.

Not tested, because we had no way to: a Mac, a real company proxy, the build of the images with your certificate, and any real language model.

## Measure your model

Once a podcast is published, `make measure` asks your model the questions that you write in `measure.toml`, and checks the lines in it. The first run makes that file from an example. The result is a table in `measure.md`, with a last column for you: is the answer right, and does its source support it? The questions, the lines and the documents' text go to your model and nowhere else. Both files stay out of Git.

For spoken questions, run `make listener` once (about 640 MB). It works without a network after that, and no recording leaves the computer.
