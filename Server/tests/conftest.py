import json
import os
import sys
import tempfile
from types import SimpleNamespace

import pytest

for name in ("GROQ_API", "PINECONE_API", "SUPABASE_URL", "SUPABASE_ANON_KEY", "ECOURTS_API_KEY", "INDIAN_KANOON_TOKEN"):
    os.environ[name] = ""  # Never touch a real service, whatever the developer's .env says.
os.environ.setdefault("INDEX_DIR", os.path.join(tempfile.gettempdir(), "lawpal-test-index"))
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="lawpal-data-")
os.environ["UPDATE_HOURS"] = "0"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app as app_module  # noqa: E402
import identity  # noqa: E402
import llm  # noqa: E402
from ecourts import ECourtsClient  # noqa: E402
from fake_ecourts import VALID_KEY, FakeECourts  # noqa: E402

USER_A = "11111111-1111-1111-1111-111111111111"
USER_B = "22222222-2222-2222-2222-222222222222"
TOKENS = {"token-a": USER_A, "token-b": USER_B}


class FakeGroq:
    """Stands in for both models. By default the answer echoes the prompt, so
    tests can see exactly what the model was given."""

    def __init__(self):
        self.plan = {}
        self.answer = None
        self.finish_reason = "stop"
        self.plan_error = self.answer_error = None
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    @property
    def planner_calls(self):
        return [c for c in self.calls if not c.get("stream")]

    @property
    def prompt(self):
        return [c for c in self.calls if c.get("stream")][-1]["messages"][-1]["content"]

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if not kwargs.get("stream"):
            if self.plan_error:
                raise self.plan_error
            content = self.plan if isinstance(self.plan, (str, type(None))) else json.dumps({"kind": "legal", **self.plan})
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])
        if self.answer_error:
            raise self.answer_error
        text = kwargs["messages"][-1]["content"] if self.answer is None else self.answer
        return self._stream(text)

    def _stream(self, text):
        for start in range(0, len(text), 7):  # Small pieces, so markers get split.
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text[start : start + 7]), finish_reason=None)])
        yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=None), finish_reason=self.finish_reason)])


@pytest.fixture
def groq(monkeypatch):
    fake = FakeGroq()
    monkeypatch.setattr(llm, "get_groq", lambda: fake)
    return fake


@pytest.fixture
def upstream():
    fake = FakeECourts()
    yield fake
    fake.close()


@pytest.fixture
def ecourts_ready(upstream, monkeypatch, tmp_path):
    client = ECourtsClient(api_key=VALID_KEY, base_url=upstream.url, store_path=str(tmp_path / "store.sqlite3"), sleep=lambda _: None)
    monkeypatch.setattr(app_module, "ecourts_client", client)
    return client


@pytest.fixture
def client(monkeypatch, groq):
    def fake_verify(token):
        if token == "supabase-down":
            raise identity.AuthUnavailable("down")
        if token not in TOKENS:
            raise identity.AuthInvalid()
        return TOKENS[token]

    monkeypatch.setattr(identity, "verify_supabase_token", fake_verify)
    app_module.rate_limiter.reset()
    return app_module.app.test_client()


def auth(token="token-a"):
    return {"Authorization": f"Bearer {token}"}


def chat(client, query="hello", headers=None, **body):
    return client.post("/chat", json={"query": query, **body}, headers=headers or {})


def sse(response):
    """Parse a server-sent event stream into [(event, data)]."""
    events = []
    for block in response.get_data(as_text=True).strip().split("\n\n"):
        event, data = block.split("\n", 1)
        events.append((event.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events
