# drex_decide for Hermes Agent

A Hermes plugin that gives the agent one tool, `drex_decide`. The agent sends a situation and a few questions, and Drex answers with numbers: a yes/no probability (`noul`), a pick-one with a probability per option (`choice`), or a score on a scale you define (`score`). The agent can then branch on those numbers instead of on its own guess.

The plugin uses only the Python standard library. It adds no dependencies.

## Install

You need Hermes and a Drex API key from <https://console.nace.ai>.

```bash
uvx drex-hermes install
hermes plugins enable drex-decide     # the command runs this for you when `hermes` is on your PATH
```

`drex-hermes install` copies the plugin into `~/.hermes/plugins/drex-decide`, enables it, and prints how to set your key. `pipx run drex-hermes install` works the same way. Use `--hermes-home PATH` for another Hermes home. If a different copy is already there, it stops and asks you to add `--force`.

Then set the key, either exported in your shell or as a line in `~/.hermes/.env`, and restart Hermes:

```bash
export DREX_API_KEY=<your key>
```

**By hand**, without Python tooling:

```bash
git clone --branch v0.1.0 https://github.com/nace-ai/drex-hermes ~/.hermes/plugins/drex-decide
hermes plugins enable drex-decide
```

Check either install with `hermes plugins doctor ~/.hermes/plugins/drex-decide --ci`. The plugin also ships a short skill (`drex-decide:drex-decide`) that tells the agent when to pick `noul`, `choice` or `score`.

**Self-managed environments** (a virtualenv, a container image, Nix): `pip install drex-hermes` into the environment Hermes runs from registers the plugin through the `hermes_agent.plugins` entry point, then `hermes plugins enable drex-decide`. The standard Hermes install manages its own environment, so use `drex-hermes install` there. If both exist, Hermes loads the directory copy once.

## Configure

| Variable | Default | |
|---|---|---|
| `DREX_API_KEY` | none | Required. |
| `DREX_BASE_URL` | `https://console.nace.ai` | API address. |
| `DREX_MODEL` | `drex-latest` | The agent can also pass `model` per call. |

The model never sees these values.

## Example

```text
$ hermes chat --query-file prompt.txt
```

with a prompt that asks the agent to triage "My payouts have been failing for 3 days and I am losing customers." with one call carrying all three question types. Hermes called `drex_decide`. Drex returned `is_urgent` 0.989, `route` billing (confidence 0.967) and `severity` 2.13 (high). Hermes wrote its triage note from those numbers:

```text
Route to Billing (route: billing). Page on-call (is_urgent: 0.98875, severity: 2.1278).
```

## Tested with

Hermes Agent v0.23.0 (2026.9.24) on macOS, with `google/gemma-4-31B-it` as the agent's model and `drex-latest` (served as `drex-max-v1.1`) as the Drex model.

All three install routes were run through `hermes chat` and called the tool against live Drex: `uvx drex-hermes install` from the built wheel, the entry point from the wheel installed in the Hermes environment, and the directory copy. The package supports Python 3.11 and newer; the unit tests pass on 3.11 and 3.14.

Unit tests (stub HTTP server, no network, no key):

```bash
python3 -m unittest discover -s tests -v
```

## When something goes wrong

The tool never raises. It returns `{"error": "..."}` and the agent keeps running.

- Bad input (no state, no questions, a `choice` without options, a `score` without levels) is rejected before any request, and the message names the field.
- No `DREX_API_KEY`: `DREX_API_KEY is not set`.
- HTTP 401: `Drex rejected the API key`. HTTP 422: Drex's own message.
- HTTP 429 (honours `Retry-After`), 5xx and network errors: up to 2 retries, then the error.
- Each attempt times out after 60 seconds.

Not supported: cancelling a request in flight. Hermes does not give tool handlers a cancel signal, so a running call finishes or times out.

On success the tool returns Drex's response as JSON, unchanged. It adds no summary line, because Hermes shows the JSON to the model directly.
