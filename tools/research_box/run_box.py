"""Run one research task in the research box (Docker image built from tools/research_box).

    python tools/research_box/run_box.py <workspace-dir> <task-file> [--image ratsinfo-research:dev] [--timeout-h 4]
                                         [--state <name>] [--session-id <id>]

The workspace holds the task's input files (e.g. plan.pdf) and receives the agent's outputs plus
run.jsonl (dsh run events), err.txt and exit.txt. Only this folder is visible to the agent.
With --state <name>, dsh keeps its home in the Docker volumes <name>-home and <name>-tmp, so a later call with
--session-id continues the same conversation, e.g. to hand back problems found in the result.
forget(<name>) removes the volumes.
Settings come from the environment (see README.md) and are handed to the container by name,
so no key appears on a command line.
"""
import argparse, json, os, pathlib, subprocess, sys, uuid

PASS = ['RESEARCH_BASE_URL', 'RESEARCH_MODEL', 'RESEARCH_API_KEY', 'RESEARCH_REASONING_EFFORT',
        'RESEARCH_CONTEXT_WINDOW', 'RESEARCH_MAX_TOKENS', 'RESEARCH_COMMAND_TIMEOUT_MS', 'RESEARCH_MAX_RETRIES',
        'RESEARCH_SEARCH_URL', 'RESEARCH_SEARCH_KIND', 'RESEARCH_SEARCH_KEY', 'RESEARCH_SEARCH_PAUSE']
IMAGE = os.environ.get('RESEARCH_IMAGE', 'ratsinfo-research:dev')


def run(work: pathlib.Path, task: str, image: str = IMAGE, timeout_h: float = 4,
        state: str | None = None, session: str | None = None, log: str = 'run', logs: pathlib.Path | None = None) -> int:
    """One run; events go to <log>.jsonl in `logs` (default: the workspace). Returns 0 on success."""
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    logs = logs or work
    logs.mkdir(parents=True, exist_ok=True)
    missing = [k for k in PASS[:3] if not os.environ.get(k)]
    if missing:
        raise SystemExit('missing environment: ' + ', '.join(missing))
    name = 'research-' + uuid.uuid4().hex[:8]
    cmd = ['docker', 'run', '--rm', '-i', '--name', name, '-v', f'{work}:/work']
    if state:
        # dsh's home (sessions, attachments, spill files) must outlive the container to continue a session. Docker
        # volumes, not host folders: dsh hard-links its attachments. A new volume starts with the image's profile.
        cmd += ['-v', f'{state}-home:/home/agent/.dsh', '-v', f'{state}-tmp:/tmp']
    for k in PASS:
        if os.environ.get(k):
            cmd += ['-e', k]  # value taken from this process's environment
    cmd.append(image)
    if session:
        cmd += ['--session-id', session]
    with open(logs / f'{log}.jsonl', 'w', encoding='utf8') as out, open(logs / f'{log}.err.txt', 'w', encoding='utf8') as err:
        try:
            r = subprocess.run(cmd, input=task, text=True, encoding='utf8', stdout=out, stderr=err, timeout=timeout_h * 3600)
            code = str(r.returncode)
        except subprocess.TimeoutExpired:
            subprocess.run(['docker', 'kill', name], capture_output=True)
            code = 'timeout'
    (logs / f'{log}.exit.txt').write_text(code)
    return 0 if code == '0' else 1


def forget(state: str) -> None:
    subprocess.run(['docker', 'volume', 'rm', '-f', f'{state}-home', f'{state}-tmp'], capture_output=True)


def session_of(logs: pathlib.Path, log: str = 'run') -> str | None:
    """The dsh session id of a finished run, to continue it."""
    for line in (logs / f'{log}.jsonl').read_text('utf8').splitlines():
        e = json.loads(line)
        if e.get('type') == 'session':
            return e['sessionId']
    return None


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('workspace'); a.add_argument('task_file')
    a.add_argument('--image', default=IMAGE); a.add_argument('--timeout-h', type=float, default=4)
    a.add_argument('--state'); a.add_argument('--session-id')
    o = a.parse_args()
    sys.exit(run(pathlib.Path(o.workspace), pathlib.Path(o.task_file).read_text('utf8'), o.image, o.timeout_h,
                 o.state, o.session_id))
