"""One server, several readers: each gets their own files, and nobody gets in without a signature."""

import base64
import json
import time
import urllib.error
import urllib.request
from contextlib import nullcontext
from types import SimpleNamespace

import jwt
import pytest
from conftest import EXAMPLE, Quiet
from cryptography.hazmat.primitives.asymmetric import ec

from pipeops import live, record, warehouse
from pipeops.config import Config
from pipeops.graph import ConfigError

HEADER = "x-goog-iap-jwt-assertion"
KEY, OTHER_KEY = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
READERS = {"ada@shop.example": "secret", "@shop.example": "internal", "guest@else.example": "public"}


def note(who="bo@shop.example", key=KEY, algorithm="ES256", **changed):
    now = time.time()
    said = {"email": who, "aud": "/this/canvas", "iss": "https://cloud.google.com/iap"}
    said = {k: v for k, v in (said | {"iat": now, "exp": now + 60} | changed).items() if v is not None}
    return jwt.encode(said, key, algorithm, headers={"kid": "one"})


@pytest.fixture
def canvas(tmp_path, follow, serve):
    """The example platform with one secret table, for three levels of readers."""
    public = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(KEY.public_key()))

    class Keys(Quiet):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"keys": [public | {"kid": "one", "alg": "ES256"}]}).encode())

    address = serve(Keys)
    manifest = tmp_path / "dbt/manifest.json"
    doc = json.loads(manifest.read_text())
    model = next(n for n in doc["nodes"].values() if n["resource_type"] == "model")
    model["name"] = model["alias"] = "zz_hidden"
    model["config"]["meta"] = model["meta"] = {"sensitivity": "secret"}
    manifest.write_text(json.dumps(doc))
    (tmp_path / "page").mkdir()
    (tmp_path / "page/index.html").write_text("the page")
    for folder in (
        "graphs",
        "Graphs",
        "assets",
    ):  # Built with a graph in it, on a disk where case is no matter.
        (tmp_path / "page" / folder).mkdir(exist_ok=True)
        (tmp_path / "page" / folder / "built.json").write_text("zz_hidden")
    config = tmp_path / "pipeops.yml"

    def share(who, **more):
        rule = {"readers": {"keys": f"{address}/", "audience": "/this/canvas", "who": who, **more}}
        config.write_text((EXAMPLE / "pipeops.yml").read_text() + "\n" + json.dumps(rule)[1:-1] + "\n")

    share(READERS)
    given = ("--config", str(config), "--serve", "0", "--page", str(tmp_path / "page"))

    def start(*more):
        platform = follow(*given, *more)
        platform.turn()
        at = serve(live._handler(platform.args))

        def get(path, signed=None, method="GET", header=HEADER, data=None):
            headers = {header: signed} if signed else {}
            if data is not None:
                headers["Content-Type"] = "application/json"
            asked = urllib.request.Request(at + path, data, headers, method=method)
            try:
                with urllib.request.urlopen(asked) as answer:
                    assert answer.headers["Cache-Control"] == "private, no-store"
                    return answer.status, answer.read().decode()
            except urllib.error.HTTPError as error:
                return error.code, error.read().decode()

        return SimpleNamespace(get=get, share=share, config=config, platform=platform)

    return start


def test_each_reader_gets_the_graph_of_their_level(canvas):
    get = canvas().get
    for who, level in {**READERS, "@shop.example": "internal"}.items():
        name = who if who[0] != "@" else f"Someone{who}"
        status, text = get("/graphs/shop.json", note(name))
        assert (status, json.loads(text)["audience"]) == (200, level)
        assert ("zz_hidden" in text) == (level == "secret")
        assert json.loads(get("/graphs/index.json", note(name))[1])[0].get("access", False) == (
            level == "secret"
        )
        assert "graph" in json.loads(get("/graphs/shop/live.json", note(name))[1])["files"]


def test_no_address_leads_to_what_others_get(canvas, tmp_path):
    get = canvas().get
    assert "zz_hidden" in (tmp_path / "out/secret/shop.json").read_text()
    for path in (
        "/graphs/secret/shop.json", "/graphs/../secret/shop.json", "/graphs/%2e%2e/secret/shop.json",
        "/graphs/shop/../../secret/shop.json", "/graphs/shop%2f..%2f..%2fsecret%2fshop.json",
        "/graphs//secret/shop.json", "/graphs/shop/access.json", "/out/secret/shop.json",
        "/../out/secret/shop.json", "/%2e%2e/out/secret/shop.json",
        f"/graphs/{tmp_path}/out/secret/shop.json", "/./graphs/built.json", "//graphs/built.json",
        "/x/../graphs/built.json", "/%67raphs/built.json", "/Graphs/built.json", "/assets/",
    ):  # fmt: skip
        for method in ("GET", "HEAD"):
            assert get(path, note(), method)[0] == 404, path
    assert get("/graphs/shop.json?audience=secret", note())[1] == get("/graphs/shop.json", note())[1]
    folder = tmp_path / "out/internal"
    assert not [p for p in folder.rglob("*") if p.is_file() and "zz_hidden" in p.read_text()]


def test_who_is_refused_finds_a_way_out(canvas):
    """What is in front can still take them for signed in, and then opens nothing else."""
    get = canvas().get
    status, page = get("/", note(exp=time.time() - 90))
    assert status == 401
    assert '<a href="/?gcp-iap-mode=CLEAR_LOGIN_COOKIE">Sign in again</a>' in page
    status, page = get("/", note("<b>eve@else.example"))
    assert (status, "&lt;b&gt;eve@else.example" in page, "Use another account" in page) == (403, True, True)


def test_a_note_can_come_as_a_bearer_token(canvas):
    served = canvas()
    served.share(READERS, header="authorization", sign_out="/oauth2/sign_out")
    status, text = served.get("/graphs/index.json", f"Bearer {note()}", header="authorization")
    assert status == 200
    assert json.loads(text)[0]["reader"] == "bo@shop.example"
    assert json.loads(text)[0]["sign_out"] == "/oauth2/sign_out"


def test_a_question_is_answered_for_the_level_of_who_asks(canvas, monkeypatch):
    monkeypatch.setattr(warehouse, "connect", lambda *_: nullcontext(lambda sql: []))
    served = canvas("--warehouse", "postgresql://nowhere/shop")
    for level, shelf in served.platform.args.each.items():
        assert shelf.asking.args.audience == level
        shelf.asking = SimpleNamespace(answer=lambda question, reader, level=level: {"to": [reader, level]})
    status, text = served.get("/graphs/shop/ask", note(), "POST", data=b"{}")
    assert (status, json.loads(text)) == (200, {"to": ["bo@shop.example", "internal"]})


def test_nothing_opens_without_a_good_signature(canvas):
    get = canvas().get
    assert get("/", note()) == (200, "the page")
    body = note().split(".")[1]
    unsigned = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT","kid":"one"}').rstrip(b"=").decode()
    bad = {
        "none at all": None,
        "just a name": "ada@shop.example",
        "not signed": f"{unsigned}.{body}.",
        "another key": note(key=OTHER_KEY),
        "a shared key": note(key="x" * 40, algorithm="HS256"),
        "for another site": note(aud="/another"),
        "from someone else": note(iss="https://evil.example"),
        "too old": note(exp=time.time() - 3600),
        "never ends": note(exp=None),
        "no name": note(email=None),
        "a name nobody checked": note(email_verified=False),
    }
    for why, signed in bad.items():
        for path in ("/", "/graphs/shop.json", "/graphs/index.json"):
            for method in ("GET", "HEAD", "POST"):
                assert get(path, signed, method)[0] == 401, (why, path, method)
    assert get("/graphs/shop.json", "ada@shop.example", header="x-goog-authenticated-user-email")[0] == 401


def test_who_is_not_listed_or_no_longer_sees_nothing(canvas):
    served = canvas()
    get, ada = served.get, note("ada@shop.example")
    for who in ("eve@evil.example", "eve@notshop.example", "eve@shop.example.evil.example"):
        assert get("/graphs/shop.json", note(who))[0] == 403
        assert get("/", note(who))[0] == 403
    assert get("/graphs/shop.json", ada)[0] == 200
    served.share({"ada@shop.example": "public"})
    served.platform.turn()
    assert "zz_hidden" not in get("/graphs/shop.json", ada)[1]
    assert get("/graphs/shop.json", note())[0] == 403
    served.config.write_text("readers: [half")
    assert [get("/graphs/shop.json", ada)[0] for _ in range(2)] == [403, 403]


def test_nobody_gets_more_than_the_audience_of_the_whole(canvas, tmp_path):
    get = canvas("--audience", "internal").get
    assert json.loads(get("/graphs/shop.json", note("ada@shop.example"))[1])["audience"] == "internal"
    assert not (tmp_path / "out/secret").exists()


def test_the_record_says_who_opened_what_once_a_day(canvas, tmp_path):
    get = canvas().get
    for _ in range(3):
        get("/graphs/shop.json", note())
    entries, broken = record.read(tmp_path / "pipeops.log.jsonl")
    opened = [(e["reader"], e["audience"]) for e in entries if e["did"] == "open"]
    assert (opened, broken) == ([("bo@shop.example", "internal")], None)


@pytest.mark.parametrize(
    "readers",
    [
        {"who": {"a@b.c": "secret"}},
        {"audience": "x", "who": {"a@b.c": "all"}},
        {"audience": "x", "who": {"everyone": "public"}},
        {"audience": "x", "keys": "http://keys.example/", "who": {}},
        {"audience": "x", "whom": {}},
        {"audience": "x", "sign_out": "javascript:alert(1)"},
    ],
)
def test_a_rule_that_says_too_little_is_refused(tmp_path, readers):
    (tmp_path / "pipeops.yml").write_text(json.dumps({"readers": readers}))
    with pytest.raises(ConfigError):
        Config.load(tmp_path / "pipeops.yml")
