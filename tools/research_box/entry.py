"""Entry point of the research box.

Starts a small search relay on 127.0.0.1 when RESEARCH_SEARCH_URL is set, then runs dsh headless with the
task on stdin. The relay holds the search key; dsh and the agent's shell never see it. The agent searches
with the `websearch` command, which asks the relay. The relay goes slowly and keeps answers for a week,
because the engines behind SearXNG lock out bursts.

    RESEARCH_SEARCH_URL   SearXNG base address (its JSON API must be on), or an mcpo gateway in front of a
                          SearXNG MCP server (RESEARCH_SEARCH_KIND=mcpo)
    RESEARCH_SEARCH_KIND  searxng (default) or mcpo
    RESEARCH_SEARCH_KEY   optional bearer key
    RESEARCH_SEARCH_PAUSE seconds between searches (default 20)
"""
import hashlib, http.server, json, os, pathlib, subprocess, sys, threading, time, urllib.parse, urllib.request

PORT = 8765
SECRET = ('RESEARCH_SEARCH_KEY',)
CACHE = pathlib.Path('/work/.search-cache')
LOCK = threading.Lock()


def ask(query: str) -> str:
    base, kind = os.environ['RESEARCH_SEARCH_URL'].rstrip('/'), os.environ.get('RESEARCH_SEARCH_KIND', 'searxng')
    head = {'User-Agent': 'research-box/0.1'}
    if os.environ.get('RESEARCH_SEARCH_KEY'):
        head['Authorization'] = 'Bearer ' + os.environ['RESEARCH_SEARCH_KEY']
    if kind == 'mcpo':
        req = urllib.request.Request(base + '/searxng_web_search', json.dumps({'query': query, 'response_format': 'json', 'num_results': 12}).encode(),
                                     head | {'Content-Type': 'application/json'})
    else:
        req = urllib.request.Request(base + '/search?' + urllib.parse.urlencode({'q': query, 'format': 'json'}), headers=head)
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=60) as r:
        data = json.load(r)
    if isinstance(data, str):
        data = json.loads(data)
    hits = [f"{x.get('title')}\n{x['url']}\n{(x.get('content') or '')[:400]}" for x in data.get('results', []) if x.get('url')]
    return '\n\n'.join(hits[:12]) or 'no results; try other words'


def search(query: str) -> str:
    kept = CACHE / (hashlib.sha256(query.encode()).hexdigest()[:16] + '.txt')
    if kept.exists() and time.time() - kept.stat().st_mtime < 7 * 86400:
        return kept.read_text('utf8')
    with LOCK:
        for attempt in range(13):
            time.sleep(float(os.environ.get('RESEARCH_SEARCH_PAUSE', 20)) if attempt == 0 else 600)
            try:
                text = ask(query)
                break
            except OSError as exc:  # the engines refuse for a while; that must never look like "nothing found"
                print(f'search refused, waiting 10 minutes: {str(exc)[:200]}', file=sys.stderr, flush=True)
        else:
            return 'ERROR: the web search has not answered for two hours'
    CACHE.mkdir(exist_ok=True)
    kept.write_text(text, 'utf8')
    return text


class Relay(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get('q', [''])[0].strip()
        body = (search(q) if q else 'ERROR: give a query').encode()
        self.send_response(200); self.send_header('Content-Type', 'text/plain; charset=utf-8'); self.send_header('Content-Length', str(len(body)))
        self.end_headers(); self.wfile.write(body)


def main() -> int:
    env = {k: v for k, v in os.environ.items() if k not in SECRET}
    if os.environ.get('RESEARCH_SEARCH_URL'):
        server = http.server.ThreadingHTTPServer(('127.0.0.1', PORT), Relay)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env['RESEARCH_SEARCH'] = 'on'
    return subprocess.run(['dsh', '--profile', 'headless', '--json', *sys.argv[1:], '-'], env=env).returncode


if __name__ == '__main__':
    sys.exit(main())
