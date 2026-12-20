# Research box

A Docker image in which a model researches one question with a real shell and Python:
the [DeepSeek Harness](https://www.npmjs.com/package/@deepseek-ai/dsh) (dsh, MIT) in headless mode,
plus Python with image and geo libraries (OpenCV, PyMuPDF, SciPy, scikit-image, shapely, pyproj, Pillow).

Why: in a holdout test on 14 unseen plans (2026-12-18) the same DeepSeek model placed every plan
correctly or plausibly when it could write and run its own code, against about half with fixed tools.

## Build

```
docker build -t ratsinfo-research:dev tools/research_box
```

`DSH_VERSION` (build arg) pins the dsh release; default `0.3.0-rc.4`. dsh needs Node 24.22.3 or newer.

## Run one task

Put the input files (for example `plan.pdf`) in an empty folder, write the task text to a file, then:

```
python tools/research_box/run_box.py <workspace-dir> <task-file>
```

The agent's outputs appear in the workspace, next to `run.jsonl` (dsh run events, one JSON object per line),
`run.err.txt` and `run.exit.txt` (`0`, an error code, or `timeout`). With `--state <dir>` dsh keeps its conversation
there, and `--session-id <id>` continues it (the id is in the first line of `run.jsonl`).

For the wiki, `tools/wiki_research_box.py` prepares the workspace, hands the task to the box, checks the
result and sends problems back into the same conversation; see its docstring.

Equivalent plain Docker call (the task on stdin, run events on stdout):

```
docker run --rm -i -v <workspace-dir>:/work -e RESEARCH_BASE_URL -e RESEARCH_MODEL -e RESEARCH_API_KEY ratsinfo-research:dev < task.txt
```

## Settings (environment)

| Variable | Required | Meaning |
|---|---|---|
| `RESEARCH_BASE_URL` | yes | OpenAI-compatible endpoint, e.g. `http://host:port/v1` |
| `RESEARCH_MODEL` | yes | model id as the server knows it |
| `RESEARCH_API_KEY` | yes | key for that endpoint (use any non-empty value if it needs none) |
| `RESEARCH_REASONING_EFFORT` | no | `off`, `low`, `high` or `max` (default `max`) |
| `RESEARCH_CONTEXT_WINDOW` | no | tokens (default 1048576) |
| `RESEARCH_MAX_TOKENS` | no | output tokens per step (default 32768) |
| `RESEARCH_MAX_RETRIES` | no | retries of a failed model request, e.g. on 429 (default 200, at most 30 s apart) |
| `RESEARCH_COMMAND_TIMEOUT_MS` | no | limit for one shell command (default 600000) |
| `RESEARCH_SEARCH_URL` | no | web search: a SearXNG address (JSON API on), or an mcpo gateway path in front of a SearXNG MCP server |
| `RESEARCH_SEARCH_KIND` | no | `searxng` (default) or `mcpo` |
| `RESEARCH_SEARCH_KEY` | no | bearer key for the search; it stays in a relay outside the agent's sandbox |
| `RESEARCH_SEARCH_PAUSE` | no | seconds between searches (default 20; the engines behind SearXNG lock out bursts) |

The model must accept images: the agent looks at the pictures it renders.

## What the agent can and cannot do

- It works in `/work` as an unprivileged user, inside the container and additionally inside dsh's own
  Linux sandbox (Landlock): it can write only `/work` and `/tmp`.
- The API key is removed from the shell environment, and other processes' environments are not readable.
- Network access is open: it fetches map services and documents itself. With a search address set, the agent
  searches with the `websearch` command; without one there is no search.
- No other folders of the host are visible; mount nothing but the task's workspace.
- dsh telemetry and the cloud web search of the default profile are switched off in `dsh-patch.yml`;
  the only model calls go to `RESEARCH_BASE_URL`.

## Files

- `Dockerfile` - the image
- `dsh-patch.yml` - patch layer for dsh's shipped headless profile; all site settings come from the environment
- `requirements.txt` - Python libraries available to the agent
- `entry.py` - starts the search relay (if configured), then dsh
- `websearch` - the agent's search command
- `run_box.py` - start one task, with a time limit (default 4 h)
