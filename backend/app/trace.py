"""Per-request trace. Metadata only (node, provider, model, latency, ok). No user text is stored."""
import json, time, uuid
from collections import deque
from pathlib import Path

_STORE: deque = deque(maxlen=300)
_LOG = Path("logs/traces.jsonl")


class Trace:
    def __init__(self):
        self.id = uuid.uuid4().hex[:12]
        self.spans: list[dict] = []
        self.llm_calls = 0
        self.t0 = time.time()

    def add(self, node, provider=None, model=None, latency_ms=0, ok=True, note=""):
        if provider:
            self.llm_calls += 1
        self.spans.append(dict(node=node, provider=provider, model=model,
                               latency_ms=int(latency_ms), ok=ok, note=note))

    def finish(self):
        _STORE.append(self)
        try:
            _LOG.parent.mkdir(exist_ok=True)
            with _LOG.open("a") as f:
                f.write(json.dumps(dict(id=self.id, total_ms=int((time.time() - self.t0) * 1000),
                                        llm_calls=self.llm_calls, spans=self.spans)) + "\n")
        except OSError:
            pass


def get(trace_id: str):
    for t in _STORE:
        if t.id == trace_id:
            return dict(id=t.id, llm_calls=t.llm_calls, spans=t.spans)
    return None
