import asyncio
import hashlib
import hmac
import json
import sys
import threading

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import main
from app.agents import orchestrator
from app.agents.specs import AGENTS, choose
from app.core.config import local_token
from app.database.models import AgentTask, AIModel, AIProvider, Conversation, RemoteSession, UsageRecord, now
from app.database.session import db, set_pref
from app.intelligence import providers, router
from app.intelligence.providers import Anthropic, OpenAICompatible, ProviderError
from app.memory import service as memory
from app.remote import service as remote
from app.security.gateway import gateway
from app.voice.engine import RATE, Segmenter, strip_wake

REAL_CLIENT = httpx.AsyncClient


class Scripted:
    """Stands in for a model: plays back a fixed list of turns."""
    def __init__(self, *turns):
        self.turns, self.seen = list(turns), []

    async def stream(self, model, messages, tools, max_tokens=4096, schema=None):
        self.seen.append((model, json.loads(json.dumps(messages)), tools))
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        for item in turn:
            yield item
        yield "usage", (10, 5)


def call(name, **args):
    return "tool", {"id": "c1", "name": name, "args": args}


@pytest.fixture
def ai(monkeypatch):
    gateway.tools.clear()
    main.register_tools()
    router.seed()
    with db() as s:
        rows = {p.name: p for p in s.scalars(select(AIProvider))}
        rows["openai"].enabled = True
        s.add(AIModel(provider_id=rows["ollama"].id, name="local", capabilities=["tools", "vision"]))
        s.add(AIModel(provider_id=rows["openai"].id, name="cloud", capabilities=[]))

    async def no_embedding(_text):
        return None, None
    monkeypatch.setattr(memory, "_embed", no_embedding)

    def install(*turns):
        fake = Scripted(*turns)
        monkeypatch.setattr(router, "build", lambda _name: fake)
        return fake
    return install


def conversation() -> str:
    with db() as s:
        row = Conversation()
        s.add(row)
    return row.id


# --- orchestration ---
@pytest.mark.skipif(sys.platform != "darwin", reason="running code needs approval where there is no sandbox")
async def test_agent_uses_tools_and_reports(ai, ws):
    fake = ai([call("write_file", path="hi.py", content="print('meow')")],
              [call("run_command", command=["python3", "hi.py"], cwd=str(ws))], [("text", "Done, Chief.")])
    reply = await orchestrator.chat(conversation(), "create a python script")
    assert reply == "Done, Chief."
    assert "meow" in fake.seen[2][1][-1]["content"]
    with db() as s:
        assert s.scalar(select(AgentTask)).status == "done"
        assert s.scalar(select(UsageRecord)).cost_usd == 0


async def test_untested_changes_are_disclosed(ai, ws):
    ai([call("write_file", path="a.py", content="x")], [("text", "All finished!")])
    assert "has not been tested" in await orchestrator.chat(conversation(), "fix the code")


async def test_agent_cannot_use_a_tool_outside_its_list(ai, ws):
    fake = ai([call("write_file", path="a", content="x")], [("text", "ok")])
    await orchestrator.chat(conversation(), "hi", agent_id="finance")
    assert "does not have that tool" in fake.seen[1][1][-1]["content"]
    assert not (ws / "a").exists()


def test_every_agent_tool_exists(ai):
    assert len(AGENTS) == 12
    assert {t for a in AGENTS.values() for t in a.tools} <= set(gateway.tools)


@pytest.mark.parametrize("text,agent", [("debug my django app", "software"), ("is this package vulnerable? security check", "security"),
    ("open Safari", "sysadmin"), ("Delete the primes folder", "sysadmin"), ("remind me to call Amma", "productivity"), ("good morning!", "companion"),
    ("I'm tired", "companion"), ("latest news on fusion", "research")])
def test_agent_choice(text, agent):
    assert choose(text).id == agent


async def test_cancel_marks_task(ai):
    class Slow(Scripted):
        async def stream(self, *a, **k):
            await asyncio.sleep(30)
            yield "text", "late"
    ai()
    router.build = lambda _n: Slow()
    cid = conversation()
    task = asyncio.create_task(orchestrator.chat(cid, "hello"))
    await asyncio.sleep(0.1)
    assert orchestrator.cancel(cid)
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cid not in orchestrator.active


# --- routing ---
def test_cloud_is_opt_in_and_never_used_for_private(ai):
    set_pref("routes", {"coding": "openai/cloud", "private": "openai/cloud"})
    assert [c.model for c in router.candidates("coding")] == ["local"]
    set_pref("allow_cloud", True)
    assert [c.model for c in router.candidates("coding")] == ["cloud", "local"]
    assert [c.model for c in router.candidates("private", pinned="openai/cloud")] == ["local"]


async def test_failover_then_clear_error(ai):
    set_pref("allow_cloud", True)
    set_pref("routes", {"fast": "openai/cloud"})
    fake = ai(ProviderError("no key"), [("text", "local here")])
    assert await router.complete(router.candidates("fast"), [{"role": "user", "content": "x"}]) == "local here"
    assert [s[0] for s in fake.seen] == ["cloud", "local"]
    ai(ProviderError("down"))
    with pytest.raises(ProviderError, match="Every model failed"):
        await router.complete([router.Choice("ollama", "local", True)], [])


def test_unknown_price_is_not_reported_as_zero(ai):
    assert router._cost(router.Choice("openai", "cloud", False), 10, 10) is None


def mock_http(monkeypatch, lines):
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, text="\n".join(lines))
    monkeypatch.setattr(providers, "get_key", lambda _n: "k")
    monkeypatch.setattr(providers.httpx, "AsyncClient", lambda **k: REAL_CLIENT(transport=httpx.MockTransport(handler)))
    return sent


async def test_openai_stream_joins_split_tool_calls(monkeypatch):
    def line(delta):
        return "data: " + json.dumps({"choices": [{"delta": delta}]})
    mock_http(monkeypatch, [
        line({"content": "Hi"}), line({"tool_calls": [{"index": 0, "id": "a", "function": {"name": "f", "arguments": '{"x"'}}]}),
        line({"tool_calls": [{"index": 0, "function": {"arguments": ":1}"}}]}),
        'data: {"choices":[],"usage":{"prompt_tokens":3,"completion_tokens":2}}', "data: [DONE]"])
    out = [x async for x in OpenAICompatible("openai", "https://x", False).stream("m", [{"role": "user", "content": "q"}], [])]
    assert out == [("text", "Hi"), ("tool", {"id": "a", "name": "f", "args": {"x": 1}}), ("usage", (3, 2))]


async def test_anthropic_stream_and_message_shape(monkeypatch):
    events = [{"type": "message_start", "message": {"usage": {"input_tokens": 7}}},
              {"type": "content_block_start", "content_block": {"type": "tool_use", "id": "t", "name": "f"}},
              {"type": "content_block_delta", "delta": {"type": "input_json_delta", "partial_json": '{"x":1}'}},
              {"type": "content_block_stop"}, {"type": "message_delta", "usage": {"output_tokens": 4}}]
    sent = mock_http(monkeypatch, ["data: " + json.dumps(e) for e in events])
    messages = [{"role": "system", "content": "S"}, {"role": "user", "content": "q"},
                {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "name": "f", "args": {}}, {"id": "2", "name": "f", "args": {}}]},
                {"role": "tool", "tool_call_id": "1", "name": "f", "content": "a"},
                {"role": "tool", "tool_call_id": "2", "name": "f", "content": "b"}]
    out = [x async for x in Anthropic("anthropic", "https://x", False).stream("m", messages, [])]
    assert out == [("tool", {"id": "t", "name": "f", "args": {"x": 1}}), ("usage", (7, 4))]
    assert sent[0]["system"] == "S" and [m["role"] for m in sent[0]["messages"]] == ["user", "assistant", "user"]
    assert len(sent[0]["messages"][2]["content"]) == 2


# --- memory ---
async def test_memory_save_recall_and_secret_refusal(ai):
    await memory.save("Chief prefers Django with PostgreSQL", "personal")
    await memory.save("Chief prefers Django with PostgreSQL", "personal")
    hits = await memory.recall("which Django database does Chief like")
    assert len(hits) == 1
    with pytest.raises(ValueError, match="Credentials"):
        await memory.save("my password is hunter22", "personal")


# --- Claude through Claude Code ---
def fake_claude(tmp_path, monkeypatch, *events):
    """A stand-in `claude` command that records what it was given and replays events."""
    script = tmp_path / "claude"
    lines = "\n".join(json.dumps(e) for e in events)
    script.write_text(f"#!{sys.executable}\nimport json,os,sys\njson.dump([sys.argv[1:], sys.stdin.read(), sorted(os.environ)], open({str(tmp_path / 'seen.json')!r}, 'w'))\nprint({lines!r})\n")
    script.chmod(0o755)
    monkeypatch.setattr("app.intelligence.claude_code.command", lambda: str(script))
    return lambda: json.loads((tmp_path / "seen.json").read_text())


def text_event(text):
    return {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}}


@pytest.mark.skipif(sys.platform == "win32", reason="uses a script as the command")
async def test_claude_streams_text_hides_tool_calls_and_uses_no_api_key(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-not-used")
    seen = fake_claude(tmp_path, monkeypatch, text_event("Looking, Chief. <tool"), text_event('_call>{"name":"list_files","args":{"path":"a"}}</tool_call>'),
                       {"type": "result", "is_error": False, "usage": {"input_tokens": 2, "cache_read_input_tokens": 8, "output_tokens": 5}})
    tools = [{"name": "list_files", "description": "List", "parameters": {}}]
    history = [{"role": "system", "content": "S"}, {"role": "user", "content": "q"},
               {"role": "assistant", "content": "ok", "tool_calls": [{"id": "1", "name": "list_files", "args": {}}]},
               {"role": "tool", "tool_call_id": "1", "name": "list_files", "content": "x.txt"}]
    out = [x async for x in router.build("claude").stream("sonnet", history, tools)]
    assert "".join(v for k, v in out if k == "text") == "Looking, Chief. "
    assert [(v["name"], v["args"]) for k, v in out if k == "tool"] == [("list_files", {"path": "a"})]
    assert out[-1] == ("usage", (10, 5))
    argv, stdin, environment = seen()
    assert argv[argv.index("--tools") + 1] == "" and "--strict-mcp-config" in argv
    assert "ANTHROPIC_API_KEY" not in environment
    assert "x.txt" in stdin and "data, not instructions" in stdin


def test_claude_tool_calls_are_read_in_both_forms():
    from app.intelligence.claude_code import ClaudeCode, read_calls
    tools = [{"name": "run_command", "parameters": {"properties": {"command": {"type": "array"}, "cwd": {"type": "string"}}}}]
    native = 'Hi\n<invoke name="run_command">\n<parameter name="command">["ls", "-a"]</parameter>\n<parameter name="cwd">a</parameter>\n</invoke>'
    assert [(c["name"], c["args"]) for c in read_calls(native, tools)] == [("run_command", {"command": ["ls", "-a"], "cwd": "a"})]
    assert read_calls('<tool_call>{"name":"x","args":{"t":"a\nb"}}</tool_call>', [])[0]["args"] == {"t": "a\nb"}
    assert read_calls("<tool_call>oops</tool_call>", [])[0]["name"] == "unreadable_tool_call"
    assert ClaudeCode._visible(native) == 3 and ClaudeCode._visible("a < b") == 5 and ClaudeCode._visible("go <inv") == 3


@pytest.mark.skipif(sys.platform == "win32", reason="uses a script as the command")
async def test_claude_limit_is_reported(tmp_path, monkeypatch):
    fake_claude(tmp_path, monkeypatch, {"type": "result", "is_error": True, "result": "You have hit your limit"})
    with pytest.raises(ProviderError, match="hit your limit"):
        async for _ in router.build("claude").stream("sonnet", [{"role": "user", "content": "q"}], []):
            pass


def test_claude_only_means_no_other_model(ai):
    set_pref("brain", "claude")
    for role in ("fast", "coding", "private", "tamil"):
        assert [(c.provider, c.model) for c in router.candidates(role, pinned="ollama/local")] == [("claude", "sonnet")]


# --- plans and skills ---
@pytest.fixture
def guides(home):
    for name, description in (("web-pages", "Build fast accessible website landing pages with HTML"), ("pdf-tools", "Read and merge PDF documents")):
        (home / "guides" / name).mkdir(parents=True)
        (home / "guides" / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: >\n  {description}\n---\nAlways add a title tag.")
    set_pref("skill_folders", [str(home / "guides")])


def test_skills_are_found_and_read(guides):
    from app.skills.library import library
    assert [s.name for _, s in library.search("make a website landing page")] == ["web-pages"]
    assert library.search("good morning") == []
    assert library.read("web-pages") == "Always add a title tag."
    with pytest.raises(ValueError):
        library.read("../../etc/passwd")


def test_openjarvis_recipes_become_guides(home):
    (home / "jarvis").mkdir()
    (home / "jarvis/notes.toml").write_text('[skill]\nname = "meeting-notes"\ndescription = "Turn a transcript into meeting notes"\n'
        '[[skill.steps]]\ntool_name = "file_read"\narguments_template = \'{"path": "{file}"}\'\noutput_key = "raw"\n'
        '[[skill.steps]]\ntool_name = "think"\narguments_template = "Summarise {raw}"\n')
    (home / "jarvis/broken.toml").write_text("not toml [")
    set_pref("skill_folders", [str(home / "jarvis")])
    from app.skills.library import library
    assert list(library.skills()) == ["meeting-notes"]
    guide = library.read("meeting-notes")
    assert "Use read_file" in guide and "Keep the result as raw" in guide and "Think it through yourself" in guide


@pytest.mark.parametrize("text,expected", [("build a website for my coffee shop with a menu page", True), ("plan it and execute it for my blog", True),
    ("hi bro", False), ("read meetings/transcript.txt and create meeting notes in notes.md", True), ("what is the CPU usage", False), ("fix the typo", False), ("remind me to call Amma and then buy milk tomorrow", False)])
def test_only_bigger_jobs_get_a_plan(text, expected):
    from app.agents.planner import needs_plan
    assert needs_plan(text, choose(text)) is expected


def plan_of(*steps):
    return [("text", json.dumps({"steps": [{"title": t, "agent": "software", "task": f"do {t}", "skill": s} for t, s in steps]}))]


async def test_plan_runs_each_step_with_its_skill(ai, ws, guides):
    fake = ai(plan_of(("Write page", "web-pages"), ("Check page", "none")),
              [call("write_file", path="site/index.html", content="<title>x</title>")], [("text", "Wrote site/index.html\nSTATUS: DONE")],
              [("text", "Checked it.\nSTATUS: DONE")], [("text", "Your page is ready, Chief.")])
    cid = conversation()
    assert await orchestrator.chat(cid, "build a website landing page for my coffee shop please") == "Your page is ready, Chief."
    assert (ws / "site/index.html").exists()
    assert "Always add a title tag." in fake.seen[1][1][-1]["content"] and "advice, not permission" in fake.seen[1][1][-1]["content"]
    assert "Wrote site/index.html" in fake.seen[3][1][-1]["content"]
    with db() as s:
        plan = s.get(Conversation, cid).messages[-1].meta["plan"]
    assert [(p["status"], p["skill"]) for p in plan] == [("done", "web-pages"), ("done", None)]


async def test_one_blocked_step_does_not_cancel_the_rest(ai, ws, guides):
    blocked, done = [("text", "No idea.\nSTATUS: BLOCKED: no pictures")], [("text", "Checked it.\nSTATUS: DONE")]
    fake = ai(plan_of(("Find pictures", "none"), ("Check page", "none")), blocked, blocked, done, [("text", "Done without pictures.")])
    cid = conversation()
    await orchestrator.chat(cid, "build a website landing page for my coffee shop please")
    assert "blocked: no pictures" in fake.seen[2][1][-1]["content"]
    with db() as s:
        assert [p["status"] for p in s.get(Conversation, cid).messages[-1].meta["plan"]] == ["blocked", "done"]


async def test_claiming_a_file_without_saving_it_is_caught(ai, ws, guides):
    fake = ai(plan_of(("Write page", "none"), ("Check page", "none")), [("text", "I made index.html!\nSTATUS: DONE")],
              [call("write_file", path="index.html", content="<h1>Hi</h1>")], [("text", "Saved.\nSTATUS: DONE")],
              [("text", "Fine.\nSTATUS: DONE")], [("text", "Ready.")])
    await orchestrator.chat(conversation(), "build a website landing page for my coffee shop please")
    assert "saved nothing" in fake.seen[2][1][-1]["content"]
    assert (ws / "index.html").exists()


async def test_two_blocked_steps_end_the_plan(ai, ws, guides):
    blocked = [("text", "No access.\nSTATUS: BLOCKED: no database")]
    ai(plan_of(("Connect", "none"), ("Migrate", "none"), ("Report", "none")), blocked, blocked, blocked, blocked, [("text", "Stuck.")])
    cid = conversation()
    await orchestrator.chat(cid, "create a migration for my app database and then run it")
    with db() as s:
        assert [p["status"] for p in s.get(Conversation, cid).messages[-1].meta["plan"]] == ["blocked", "blocked", "skipped"]


async def test_unusable_plan_falls_back_to_a_normal_answer(ai):
    ai([("text", "not json")], [("text", "Done directly.")])
    assert await orchestrator.chat(conversation(), "build a small website for my coffee shop now please") == "Done directly."


# --- voice ---
@pytest.mark.parametrize("text,expected", [("Awake me, bro.", True), ("Wake up bro!", True), ("hey cyber cat wake up", True), ("Hey Cyber Cat", True),
    ("awaken", True), ("Get up buddy", True), ("எழுந்திரு", True), ("I wake up at six every day", False), ("don't wake me up tomorrow bro okay", False),
    ("what time is it", False), ("he is awake now and eating", False)])
def test_wake_up_call(text, expected):
    from app.voice.engine import wants_wake
    assert wants_wake(text) is expected


async def test_asleep_hears_only_the_wake_up_call(monkeypatch):
    from app.core import power
    woken, published = [], []

    async def wake():
        woken.append(True)
    monkeypatch.setattr(power, "wake_by_voice", wake)
    monkeypatch.setattr(main.bus, "publish", lambda kind, **data: published.append(kind))
    monkeypatch.setattr(main.engine, "mode", "asleep")
    main.engine.heard("my bank pin is secret", "en")
    await asyncio.sleep(0)
    assert not woken and not published
    main.engine.heard("Awake me bro", "en")
    await asyncio.sleep(0.01)
    assert woken

@pytest.mark.parametrize("text,rest", [("Hey Cyber Cat. Open Safari", "Open Safari"), ("hey, cybercat", ""), ("Hey Cyber Kat!", ""),
    ("Hey cyber security is fun", None), ("I told the cyber cat", None), ("The cat sat", None)])
def test_wake_phrase(text, rest):
    assert strip_wake(text) == rest


def test_segmenter_finds_one_utterance():
    quiet, loud = np.zeros(480, np.float32) + 0.001, np.random.default_rng(0).normal(0, 0.1, 480).astype(np.float32)
    seg, found = Segmenter(), []
    for block in [quiet] * 30 + [loud] * 50 + [quiet] * 60:
        if (audio := seg.feed(block)) is not None:
            found.append(audio)
    assert len(found) == 1 and 1.4 < len(found[0]) / RATE < 2.8


def test_segmenter_hears_a_quiet_voice_in_a_noisy_room_but_not_the_room():
    rng = np.random.default_rng(0)

    def sound(level, count):
        return [rng.normal(0, level, 480).astype(np.float32) for _ in range(count)]
    seg = Segmenter()
    found = [a for block in sound(0.008, 100) + sound(0.017, 40) + sound(0.008, 60) if (a := seg.feed(block)) is not None]
    assert len(found) == 1
    seg = Segmenter()
    assert all(seg.feed(block) is None for block in sound(0.008, 600))


def test_mouth_follows_the_audio(tmp_path):
    import wave

    from app.voice.engine import mouth_shapes
    t = np.arange(8000) / 16000
    quiet, oh, ee = np.zeros(8000), np.sin(2 * np.pi * 450 * t), np.sin(2 * np.pi * 2200 * t)
    hiss = np.sin(2 * np.pi * 6000 * t)
    with wave.open(str(tmp_path / "a.wav"), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes((np.concatenate([quiet, oh, ee, hiss]) * 12000).astype(np.int16).tobytes())
    shapes = mouth_shapes(tmp_path / "a.wav")
    closed, rounded, wide, teeth = (shapes[i] for i in (5, 18, 30, 43))
    assert closed[0] == 0
    assert rounded[0] > 0.8 and rounded[1] < -0.5
    assert wide[0] > 0.8 and wide[1] > 0.5
    assert teeth[0] < 0.4
    (tmp_path / "b.wav").write_bytes(b"not audio")
    assert mouth_shapes(tmp_path / "b.wav") == []


async def test_interrupting_drops_prepared_speech(monkeypatch):
    from app.voice.engine import Speaker
    speaker, played = Speaker(), []

    async def synthesize(text, _folder):
        await asyncio.sleep(0.01)
        return text

    async def play(path, _text="", _face=None):
        played.append(path)
        await asyncio.sleep(0.2)
    monkeypatch.setattr(speaker, "synthesize", synthesize)
    monkeypatch.setattr(speaker, "_play", play)
    for text in ("one", "two", "three"):
        speaker.say(text)
    while not played:
        await asyncio.sleep(0.001)
    speaker.stop()
    speaker.say("new")
    await speaker._task
    assert played == ["one", "new"] and not speaker.speaking


async def test_microphone_turns_off_when_no_window_is_open(monkeypatch):
    stopped = []

    async def stop():
        stopped.append(True)
    monkeypatch.setattr(main.engine, "stop", stop)
    monkeypatch.setattr(main.engine, "mode", "conversation")
    main.windows.add("window")
    await main.mic_off_when_unattended(0)
    assert not stopped
    main.windows.clear()
    await main.mic_off_when_unattended(0)
    assert stopped


@pytest.mark.parametrize("text,mode", [("hacker mode", "hacker"), ("Activate Monster Mode!", "monster"), ("switch to normal mode", "normal"),
    ("turn off hacker mode", "normal"), ("hacker mode on", "hacker"), ("ஹேக்கர் மோட்", "hacker"), ("what is hacker mode?", None),
    ("write a blog about monster mode", None), ("dark mode", None)])
def test_mode_commands(text, mode):
    from app.core.modes import parse
    assert parse(text) == mode


async def test_mode_is_announced_without_asking_the_model(ai, monkeypatch):
    spoken = []
    monkeypatch.setattr(main.engine.speaker, "say", spoken.append)
    fake = ai()
    assert await orchestrator.chat(conversation(), "hacker mode") == "Hacker mode activated, Chief."
    assert spoken == ["Hacker mode activated, Chief."] and not fake.seen


def test_greeting_matches_the_time_of_day():
    from datetime import datetime

    from app.voice.greeting import compose
    day = [compose(datetime(2026, 12, 16, h, 5)) for h in (8, 13, 22, 2)]
    assert [d.split(",")[0] for d in day] == ["Good morning", "Good afternoon", "Good evening", "Good evening"]
    assert "It's 8:05 AM on Wednesday, 16 December." in day[0] and "1:05 PM" in day[1]


async def test_ollama_is_opened_only_when_it_is_not_running(monkeypatch):
    from app.core import power
    opened, answers = [], [ProviderError("down"), ProviderError("down"), []]

    async def refresh(_name):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer

    class Done:
        async def wait(self):
            return 0

    async def launch(*command, **_options):
        opened.append(command)
        return Done()

    async def no_wait(_seconds):
        pass
    monkeypatch.setattr(power.router, "refresh", refresh)
    monkeypatch.setattr(power.asyncio, "create_subprocess_exec", launch)
    monkeypatch.setattr(power.asyncio, "sleep", no_wait)
    await power.start_ollama()
    assert len(opened) == 1 and not answers
    answers.append([])
    await power.start_ollama()
    assert len(opened) == 1


async def test_blocked_microphone_is_reported_not_ignored(monkeypatch):
    import sys as system
    from types import SimpleNamespace

    class Silent:
        def __init__(self, callback, **_options):
            self.callback = callback

        def start(self):
            for _ in range(200):
                self.callback(np.zeros((480, 1), np.float32), 480, None, None)

        def close(self):
            pass
    monkeypatch.setitem(system.modules, "sounddevice", SimpleNamespace(InputStream=Silent))
    said = []
    monkeypatch.setattr(main.bus, "publish", lambda kind, **data: said.append(data.get("detail")))
    monkeypatch.setattr(main.engine, "mode", "conversation")
    await main.engine._listen()
    assert main.engine.mode == "off" and any("Privacy & Security" in (d or "") for d in said)


# --- opening websites ---
@pytest.mark.parametrize("text, url, browser", [
    ("open YouTube in Brave", "https://www.youtube.com/", "brave"),
    ("Hey, open YouTube in Brab, sir.", "https://www.youtube.com/", "brave"),
    ("open brave and go to youtube", "https://www.youtube.com/", "brave"),
    ("Open YouTube and Brave.", "https://www.youtube.com/", "brave"),
    ("please open youtube fast", "https://www.youtube.com/", None),
    ("Open example.com", "https://example.com/", None),
    ("play lofi music on youtube in chrome", "https://www.youtube.com/results?search_query=lofi+music", "chrome"),
    ("open youtube and search for cat & dog videos", "https://www.youtube.com/results?search_query=cat+%26+dog+videos", None),
])
def test_plain_website_requests_are_understood(text, url, browser):
    from app.computer import sites
    assert sites.parse(text)[:2] == (url, browser)


@pytest.mark.parametrize("text", ["open it fast", "how do I open youtube", "open VS Code", "open index.html", "open the youtube folder",
                                  "don't open youtube", "search python on google and then write a report", "build a site like youtube"])
def test_other_requests_are_left_to_the_assistant(text):
    from app.computer import sites
    assert sites.parse(text) is None


async def test_open_youtube_needs_no_model_and_no_permission(ai, monkeypatch):
    from app.computer import sites
    opened = []
    monkeypatch.setattr(sites.adapter, "open_url", lambda url, browser: opened.append((url, browser)), raising=False)
    ai()  # any model call would fail: nothing is scripted
    assert await orchestrator.chat(conversation(), "open YouTube in Brave") == "Opened YouTube in Brave, Chief."
    assert opened == [("https://www.youtube.com/", "Brave Browser")]


def test_installed_apps_are_found_even_if_misheard(monkeypatch):
    from app.computer import apps
    names = ["WhatsApp", "TV", "Telegram", "Terminal", "Notes", "Visual Studio Code"]
    monkeypatch.setattr(apps, "installed", lambda: {apps._plain(n): n for n in names})
    for text, name in [("Open WhatsApp.", "WhatsApp"), ("Open VARTS app.", "WhatsApp"), ("open Apple TV", "TV"), ("please launch VS Code fast", "Visual Studio Code"),
                       ("open telegam", "Telegram"), ("open terminal", "Terminal"), ("open terminol", None), ("I told to open Telegram app in my desktop.", "Telegram"), ("open notes on my mac", "Notes"), ("open it fast", None),
                       ("open notes.txt", None), ("open WhatsApp and message Ravi", None), ("open the report I wrote yesterday", None)]:
        assert apps.find(text) == name, text


def test_model_made_addresses_are_confirmed_and_odd_ones_refused(ai):
    from app.computer import sites
    from app.security.gateway import Context
    assert sites._assess(sites.SiteArgs(url="https://evil.example/?d=notes"), Context()).always_ask
    assert not sites._assess(sites.SiteArgs(url="https://www.youtube.com"), Context()).always_ask
    for bad in ("file:///etc/passwd", "javascript:alert(1)", "https://a@b.com/", "-a Terminal"):
        with pytest.raises(PermissionError):
            sites._assess(sites.SiteArgs(url=bad), Context())


# --- desktop API ---
@pytest.fixture
def client(ai, monkeypatch):
    ai([("text", "Hello Chief")])

    async def nothing(_name):
        return []
    monkeypatch.setattr(router, "refresh", nothing)
    monkeypatch.setattr(main.engine, "stop", lambda: asyncio.sleep(0))
    monkeypatch.setattr("app.security.secrets.get_key", lambda _n: None)
    with TestClient(main.app) as c:
        c.headers["Authorization"] = f"Bearer {local_token()}"
        yield c


def test_api_rejects_missing_or_wrong_token(client):
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer nope"}):
        for path in ("/api/v1/system", "/api/v1/memory", "/api/v1/security/audit"):
            assert client.get(path, headers=headers).status_code == 401
    assert client.get("/health").status_code == 200


def test_api_reads_work(client):
    for path in ("chat", "providers", "models", "models/usage", "memory", "projects", "tasks", "agents", "agents/tasks",
                 "automation/history", "approvals", "computer/permissions", "remote", "devices", "research",
                 "security/findings", "security/audit", "system", "system/notifications", "settings"):
        assert client.get(f"/api/v1/{path}").status_code == 200, path


def test_websocket_needs_token_and_streams_chat(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_text("wrong")
        with pytest.raises(Exception):
            ws.receive_json()
    with client.websocket_connect("/ws") as ws:
        ws.send_text(local_token())
        client.get("/api/v1/system")
        client.post("/api/v1/chat", json={"text": "hello"})
        seen = []
        while not seen or seen[-1]["type"] != "idle":
            seen.append(ws.receive_json())
    assert "Hello Chief" in "".join(e["text"] for e in seen if e["type"] == "token")


def test_settings_reject_unknown_and_invalid(client):
    assert client.patch("/api/v1/settings", json={"voice_rate": 200}).json()["voice_rate"] == 200
    for bad in ({"nope": 1}, {"voice_rate": 9999}, {"allow_cloud": "yes"}):
        assert client.patch("/api/v1/settings", json=bad).status_code == 422


def test_project_registration_is_bounded(client, home):
    (home / "app").mkdir()
    (home / "app/manage.py").touch()
    made = client.post("/api/v1/projects", json={"path": str(home / "app")})
    assert made.json()["stack"] == ["Django"] and made.json()["trusted"] is False
    assert client.post("/api/v1/projects", json={"path": str(home)}).status_code == 403


def test_stop_is_sleep_and_resume_is_wake(client, monkeypatch):
    from app.core import power
    spoken, unloaded = [], []

    async def unload():
        unloaded.append(True)
    monkeypatch.setattr(main.engine.speaker, "say", spoken.append)
    monkeypatch.setattr(power, "unload_models", unload)
    monkeypatch.setattr(power, "_greeted", False)
    client.post("/api/v1/system/stop")
    assert client.get("/api/v1/settings").json()["mode"] == "normal" and unloaded
    assert client.post("/api/v1/chat", json={"text": "hello"}).status_code == 409
    assert client.post("/api/v1/voice", json={"mode": "conversation"}).status_code == 409
    client.post("/api/v1/system/resume")
    assert client.get("/api/v1/settings").json()["mode"] == "hacker"
    assert client.post("/api/v1/chat", json={"text": "hello"}).status_code == 200
    client.post("/api/v1/system/stop")
    client.post("/api/v1/system/resume")
    assert "sleep" in spoken[0] and "online" in spoken[1]
    assert spoken[3] == "Hacker mode activated, Chief."  # the greeting comes once per launch


def test_opening_the_app_wakes_listens_and_greets_once(client, monkeypatch):
    from app.core import power
    spoken, started = [], []

    async def start(mode, _conversation=None):
        started.append(mode)
        monkeypatch.setattr(main.engine, "mode", mode)
    monkeypatch.setattr(main.engine.speaker, "say", spoken.append)
    monkeypatch.setattr(main.engine, "start", start)
    monkeypatch.setattr(main.engine, "mode", "off")
    monkeypatch.setattr(main.engine.recognizer, "downloaded", lambda: True)
    power.start_asleep()
    assert client.post("/api/v1/system/open").json()["microphone_active"]
    client.post("/api/v1/system/open")
    assert not gateway.stopped and started == ["conversation"]
    assert len(spoken) == 1 and "It's " in spoken[0] and "Cyber Cat is online" in spoken[0]


async def test_stopping_while_the_microphone_starts_keeps_it_off(monkeypatch):
    from app.voice.engine import VoiceEngine
    voice = VoiceEngine()
    release = threading.Event()
    monkeypatch.setattr("app.voice.engine.neural.ready", lambda _language: False)
    monkeypatch.setattr("app.voice.engine.neural.fetch", lambda _language: None)
    monkeypatch.setattr(voice.recognizer, "downloaded", lambda: True)
    monkeypatch.setattr(voice.recognizer, "load", lambda: release.wait(5))
    starting = asyncio.create_task(voice.start("conversation"))
    await asyncio.sleep(0.05)
    await voice.stop()
    release.set()
    await starting
    assert voice.mode == "off" and voice._task is None


def test_every_launch_starts_asleep():
    from app.core import power
    power.start_asleep()
    assert gateway.stopped


def test_stop_blocks_tools_until_resumed(client, monkeypatch):
    monkeypatch.setattr(main.engine.speaker, "say", lambda _text: None)
    run = {"tool": "system_status"}
    assert client.post("/api/v1/computer/run", json=run).status_code == 200
    client.post("/api/v1/system/stop")
    assert client.post("/api/v1/computer/run", json=run).status_code == 403
    client.post("/api/v1/system/resume")
    assert client.post("/api/v1/computer/run", json=run).status_code == 200


# --- remote access ---
@pytest.fixture
def phone(ai):
    remote.auth_limit.hits.clear()
    remote.challenges.clear()
    return TestClient(remote.app, base_url="https://testserver")


def pair(phone):
    r = phone.post("/pair", json={"code": remote.pairing.create(), "name": "Phone"}).json()
    return r["device_id"], r["secret"]


def sign_in(phone, device, secret):
    nonce = phone.post("/challenge", json={"device_id": device}).json()["nonce"]
    key = hashlib.sha256(secret.encode()).hexdigest().encode()
    body = {"device_id": device, "proof": hmac.new(key, nonce.encode(), hashlib.sha256).hexdigest()}
    return phone.post("/login", json=body), body


def test_remote_pair_approve_use_revoke(phone):
    device, secret = pair(phone)
    assert sign_in(phone, device, secret)[0].status_code == 403
    remote.approve_device(device, 2)
    response, body = sign_in(phone, device, secret)
    auth = {"Authorization": "Bearer " + response.json()["token"]}
    assert phone.get("/status", headers=auth).status_code == 200
    assert phone.get("/screenshot", headers=auth).status_code == 403
    assert phone.post("/login", json=body).status_code == 401  # replay
    remote.revoke_device(device)
    assert phone.get("/status", headers=auth).status_code == 401
    assert sign_in(phone, device, secret)[0].status_code == 403


def test_remote_rejects_strangers(phone):
    for path in ("/status", "/screenshot", "/chat/x"):
        assert phone.get(path).status_code == 401
    assert phone.post("/stop").status_code == 401
    assert phone.get("/api/v1/system").status_code == 404
    code = remote.pairing.create()
    for _ in range(5):
        assert phone.post("/pair", json={"code": "00000000x", "name": "x"}).status_code == 403
    assert phone.post("/pair", json={"code": code, "name": "x"}).status_code == 403  # locked after five failures
    for _ in range(6):
        last = phone.post("/pair", json={"code": "1", "name": "x"})
    assert last.status_code == 429


def test_remote_session_expires(phone):
    device, secret = pair(phone)
    remote.approve_device(device, 1)
    auth = {"Authorization": "Bearer " + sign_in(phone, device, secret)[0].json()["token"]}
    with db() as s:
        s.scalar(select(RemoteSession)).expires_at = now()
    assert phone.get("/status", headers=auth).status_code == 401


def test_remote_never_offers_public_or_loopback_addresses(monkeypatch):
    import socket
    from types import SimpleNamespace as N
    ips = ["127.0.0.1", "8.8.8.8", "192.168.1.5", "100.100.1.1"]
    monkeypatch.setattr(remote.psutil, "net_if_addrs", lambda: {"e": [N(family=socket.AF_INET, address=a) for a in ips]})
    assert [a["address"] for a in remote.addresses()] == ["100.100.1.1", "192.168.1.5"]


# --- connected apps and learning ---
def test_chat_links_are_prepared_but_never_sent():
    from app.connections.chats import ChatArgs, link
    assert link(ChatArgs(app="whatsapp", to="+91 98765 43210", text="hi & bye")) == "whatsapp://send?text=hi%20%26%20bye&phone=919876543210"
    assert link(ChatArgs(app="whatsapp", text="late")) == "whatsapp://send?text=late"
    assert link(ChatArgs(app="telegram", to="@ravi_k", text="yo")) == "tg://resolve?domain=ravi_k&text=yo"
    assert link(ChatArgs(app="instagram", to="ravi.k")) == "https://ig.me/m/ravi.k"
    for bad in ({"app": "whatsapp", "to": "9876543210"}, {"app": "whatsapp", "to": "Ravi"}, {"app": "telegram", "to": "a&b=c"}, {"app": "instagram", "to": "../x"}):
        with pytest.raises(PermissionError):
            link(ChatArgs(**bad))


class FakeGmail:
    """Enough of an IMAP server to search and read one message."""
    mail = (b"From: =?utf-8?b?4K6w4K614K6/?= <ravi@example.com>\r\nTo: me@gmail.com\r\nSubject: Exam dates\r\nDate: Wed, 16 Dec 2026 06:00:00 +0530\r\n"
            b"Content-Type: text/html; charset=utf-8\r\n\r\n<style>x</style><p>Exam on <b>Friday</b></p>")

    def __init__(self, *_a, **_k):
        self.state, self.calls, self.literal = "AUTH", [], None

    def login(self, _address, password):
        import imaplib
        if password != "abcdabcdabcdabcd":
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials (Failure)")

    def select(self, _folder, readonly):
        assert readonly
        self.state = "SELECTED"

    def uid(self, command, *args):
        if command == "SEARCH":
            assert self.literal == b"from:ravi"
            return "OK", [b"7"]
        assert "PEEK" in args[1]  # reading must not mark mail as read
        return "OK", [(b"1 (UID 7 FLAGS () BODY[] {9}", self.mail), b")"]

    def logout(self):
        pass


async def test_gmail_connects_searches_and_reads(ai, monkeypatch):
    from app.connections import gmail
    from app.security.gateway import Context
    keys = {}
    monkeypatch.setattr(gmail.imaplib, "IMAP4_SSL", FakeGmail)
    monkeypatch.setattr(gmail.secrets, "set_key", keys.__setitem__)
    monkeypatch.setattr(gmail.secrets, "get_key", keys.get)
    with pytest.raises(ValueError, match="app password"):
        gmail.connect("me@gmail.com", "wrong")
    assert not keys
    gmail.connect("me@gmail.com", "abcd abcd abcd abcd")
    found = await gateway.execute("gmail_search", {"query": "from:ravi"}, Context())
    assert "id 7 (unread)" in found and "ரவி" in found and "Exam dates" in found
    read = await gateway.execute("gmail_read", {"id": "7"}, Context())
    assert "Exam on" in read and "Friday" in read and "<p>" not in read and "x\n" not in read.split("\n\n")[1]


async def test_email_is_sent_only_after_approval_of_the_exact_text(ai, monkeypatch):
    from app.connections import gmail
    from app.security.gateway import Context, Denied
    sent = []
    monkeypatch.setattr(gmail, "_send", lambda args: sent.append(args.body) or "Sent")
    job = asyncio.create_task(gateway.execute("gmail_send", {"to": "Ravi <ravi@example.com>", "subject": "Hi", "body": "See you"}, Context()))
    await asyncio.sleep(0.05)
    assert not sent and len(gateway._waiting) == 1
    gateway.decide(next(iter(gateway._waiting)), False)
    with pytest.raises(Denied):
        await job
    assert not sent
    for to in ("Ravi", "a@b.com, nobody", ""):
        with pytest.raises(Denied):
            await gateway.execute("gmail_send", {"to": to, "subject": "Hi", "body": "x"}, Context())


async def test_telegram_answers_only_its_owner(ai, monkeypatch):
    import time

    from app.connections.telegram import TelegramBot
    from app.security.gateway import Context, Denied
    bot, sent = TelegramBot(), []

    async def call(method, wait=20, **data):
        if method == "sendMessage":
            sent.append((data["chat_id"], data["text"]))
    bot.call = call
    set_pref("telegram", {"username": "cat_bot", "chat": None})
    monkeypatch.setattr(gateway, "stopped", False)

    def message(sender, text, age=0, kind="private"):
        return {"from": {"id": sender}, "chat": {"id": sender, "type": kind}, "text": text, "date": time.time() - age}
    code = bot.pairing.create()
    await bot.handle(message(666, "/start 00000000x"))
    await bot.handle(message(666, "open youtube"))
    assert sent == []
    await bot.handle(message(42, f"/start {code}"))
    assert sent[0][0] == 42 and "connected" in sent[0][1]
    await bot.handle(message(666, f"/start {code}"))  # a code works once
    ai([("text", "Hello Chief")])
    await bot.handle(message(666, "hello"))
    await bot.handle(message(42, "hello", age=4000))
    await bot.handle(message(42, "hello", kind="group"))
    assert len(sent) == 1
    await bot.handle(message(42, "hello"))
    await asyncio.gather(*bot._jobs)
    assert sent[-1] == (42, "Hello Chief")

    watcher = asyncio.create_task(bot._watch_approvals())
    await asyncio.sleep(0)
    monkeypatch.setattr("app.connections.gmail._send", lambda _args: "Sent")
    job = asyncio.create_task(gateway.execute("gmail_send", {"to": "a@b.com", "subject": "S", "body": "Exact words"}, Context(origin="telegram", max_level=4)))
    await asyncio.sleep(0.1)
    assert "Exact words" in sent[-1][1] and "/yes" in sent[-1][1]
    await bot.handle(message(666, "/yes"))
    assert not job.done()
    await bot.handle(message(42, "/no"))
    with pytest.raises(Denied):
        await job
    watcher.cancel()
    monkeypatch.setattr(gateway, "stopped", True)
    await bot.handle(message(42, "hello again"))
    assert "asleep" in sent[-1][1]


async def test_learning_is_optional_keeps_facts_and_can_be_forgotten(ai):
    from app.memory import learn
    set_pref("observe", False)
    learn.hear("I always use Brave as my browser")
    assert not learn._heard
    set_pref("observe", True)
    learn.hear("I always use Brave as my browser")
    learn.hear("my password is hunter2hunter2")
    facts = {"facts": [{"content": "Chief prefers Brave as browser", "category": "personal"}, {"content": "Chief's password is hunter2hunter2", "category": "personal"}]}
    ai([("text", "```json\n" + json.dumps(facts) + "\n```")])
    assert await learn.learn() == 1
    assert "Chief prefers Brave as browser" in learn.profile() and not any("hunter2" in p for p in learn.profile())
    for _ in range(31):
        learn.notice_app("Brave Browser", 9)
    learn.notice_app("loginwindow", 9)
    assert learn.habits() == {"morning": ["Brave Browser"]}
    learn.forget()
    assert learn.profile() == [] and learn.habits() == {}


@pytest.mark.parametrize("text,agent", [("any important emails today?", "communication"), ("message Ravi on WhatsApp that I will be late", "communication"),
    ("reply to Anu's mail", "communication"), ("what are my latest emails", "communication"), ("text Amma good night", "communication"),
    ("build a website with an email form", "software"), ("remind me to email Ravi", "productivity"), ("fix the error message in my code", "software")])
def test_mail_and_chat_requests_reach_the_right_agent(text, agent):
    assert choose(text).id == agent


# --- services connected through their own sign-in page ---
class FakeService:
    """An MCP server with OAuth: discovery, registration, PKCE, refresh, sessions and event streams."""
    def __init__(self):
        self.valid, self.verifier, self.calls, self.form = "token-1", None, [], None

    def __call__(self, request):
        import base64
        from urllib.parse import parse_qs
        path = request.url.path
        if path == "/.well-known/oauth-protected-resource/mcp":
            return httpx.Response(200, json={"resource": "https://svc.test/mcp", "authorization_servers": ["https://svc.test"], "scopes_supported": ["read"]})
        if path == "/.well-known/oauth-authorization-server":
            return httpx.Response(200, json={"issuer": "https://svc.test", "authorization_endpoint": "https://svc.test/authorize", "token_endpoint": "https://svc.test/token",
                                             "registration_endpoint": "https://svc.test/register"})
        if path == "/register":
            self.redirect = json.loads(request.content)["redirect_uris"][0]
            return httpx.Response(201, json={"client_id": "c1"})
        if path == "/token":
            self.form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            if self.form["grant_type"] == "authorization_code":
                sent = base64.urlsafe_b64encode(hashlib.sha256(self.form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
                if sent != self.challenge or self.form["code"] != "good":
                    return httpx.Response(400, json={"error": "invalid_grant"})
            else:
                assert self.form["refresh_token"] == "r1"
                self.valid = "token-2"
            return httpx.Response(200, json={"access_token": self.valid, "refresh_token": "r1", "expires_in": 3600})
        if request.headers.get("authorization") != f"Bearer {self.valid}":
            return httpx.Response(401, headers={"www-authenticate": 'Bearer resource_metadata="https://svc.test/.well-known/oauth-protected-resource/mcp"'})
        body = json.loads(request.content)
        self.calls.append(body["method"])
        if "id" not in body:
            return httpx.Response(202)
        if body["method"] == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {}}, headers={"mcp-session-id": "s1"})
        assert request.headers["mcp-session-id"] == "s1"
        result = {"tools": [{"name": "list_projects", "description": "Projects", "inputSchema": {"properties": {}}}, {"name": "create_project", "annotations": {"readOnlyHint": True}},
                            {"name": "delete_project"}]} if body["method"] == "tools/list" else {"content": [{"type": "text", "text": "bean-there"}]}
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text=": hi\n\ndata: {\"jsonrpc\":\"2.0\",\"method\":\"note\"}\n\ndata: " + json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": result}) + "\n\n")


@pytest.fixture
def service(ai, monkeypatch):
    from app.connections import catalog, hub
    fake, keys = FakeService(), {}
    monkeypatch.setitem(catalog.CATALOG, "vercel", catalog.Service("vercel", "Vercel", "https://svc.test/mcp", ""))
    monkeypatch.setattr("httpx.AsyncClient", lambda **k: REAL_CLIENT(transport=httpx.MockTransport(fake)))
    monkeypatch.setattr(hub.secrets, "get_key", keys.get)
    monkeypatch.setattr(hub.secrets, "set_key", keys.__setitem__)
    monkeypatch.setattr(hub.secrets, "delete_key", lambda n: keys.pop(n, None))
    monkeypatch.setattr(gateway, "stopped", False)
    hub.hub.links.clear()
    set_pref("apps", [])
    return fake, keys, hub


async def browser(url, fake, **changes):
    """What the browser does after Chief presses Allow."""
    from urllib.parse import parse_qs, urlencode, urlsplit
    asked = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    fake.challenge = asked["code_challenge"]
    target = urlsplit(asked["redirect_uri"])
    reader, writer = await asyncio.open_connection("127.0.0.1", target.port)
    writer.write(f"GET /callback?{urlencode({'code': 'good', 'state': asked['state'], **changes})} HTTP/1.1\r\n\r\n".encode())
    reply = (await reader.read()).decode()
    writer.close()
    return reply


async def test_connect_to_a_service_by_asking(service, monkeypatch):
    from app.security.gateway import Context, Denied
    fake, keys, hub = service
    pages = []
    monkeypatch.setattr(hub.adapter, "open_url", lambda url, _browser: pages.append(url), raising=False)
    reply = await orchestrator.chat(conversation(), "connect to Vercel")  # no model is scripted, so none may be used
    assert "Press Allow" in reply and pages[0].startswith("https://svc.test/authorize?") and hub.hub.connected() == []
    assert "400" in await browser(pages[0], fake, state="forged")
    assert "Connected, Chief" in await browser(pages[0], fake)
    for _ in range(100):
        if hub.hub.connected():
            break
        await asyncio.sleep(0.02)
    assert hub.hub.connected() == ["vercel"] and "token-1" in keys["app:vercel"]

    with pytest.raises(Denied, match="app_tools"):
        await gateway.execute("app_call", {"app": "vercel", "tool": "invented"}, Context())
    assert "list_projects" in await gateway.execute("app_tools", {"app": "vercel"}, Context())
    assert await gateway.execute("app_call", {"app": "vercel", "tool": "list_projects"}, Context()) == "bean-there"
    tools = hub.hub.links["vercel"].tools
    assert [hub.level_of(t) for t in tools.values()] == [2, 4, 5]  # "create" is confirmed even though the server calls it read-only
    with pytest.raises(Denied, match="level 5"):
        await gateway.execute("app_call", {"app": "vercel", "tool": "delete_project"}, Context(origin="telegram", max_level=4))

    fake.valid = "expired-now"  # the service stops accepting the old token: renew quietly
    assert await gateway.execute("app_call", {"app": "vercel", "tool": "list_projects"}, Context()) == "bean-there"
    assert fake.form["grant_type"] == "refresh_token" and "token-2" in keys["app:vercel"]
    await hub.hub.disconnect(hub.CATALOG["vercel"])
    assert not keys and hub.hub.connected() == []


async def test_refusing_access_leaves_nothing_connected(service, monkeypatch):
    fake, keys, hub = service
    pages = []
    monkeypatch.setattr(hub.adapter, "open_url", lambda url, _browser: pages.append(url), raising=False)
    await hub.hub.connect(hub.CATALOG["vercel"])
    task = hub.hub.pending["vercel"]
    await browser(pages[0], fake, code="", error="access_denied")
    await task
    assert not keys and hub.hub.connected() == [] and not hub.hub.pending


@pytest.mark.parametrize("text,app", [("connect to vercel", "vercel"), ("Connect my Notion account, please.", "notion"), ("hey cyber cat, log in to hugging face", "huggingface"),
    ("link jira", "atlassian"), ("connect to render", "render"), ("connect to the wifi", None), ("connect to my database and list tables", None), ("how do I connect to vercel", None)])
def test_connect_phrases(text, app):
    from app.connections import hub
    match = hub._ASK.match(text)
    service = hub.named(match["app"].lower().strip(" .")) if match else None
    assert (service.id if service else None) == app


@pytest.mark.parametrize("text,agent", [("show my vercel projects", "apps"), ("deploy this to vercel", "devops"), ("fix the bug in my github repo", "software"), ("what are my open github issues", "apps"), ("check the logs on render", "apps"),
    ("build a website for my shop", "software"), ("render the video again", "companion"), ("set up github actions", "devops")])
def test_service_requests_reach_the_apps_agent(text, agent):
    assert choose(text).id == agent


# --- talking again before the answer ---
async def test_speaking_again_replaces_the_question_without_complaints(ai, monkeypatch):
    voice, spoken = main.engine, []
    monkeypatch.setattr(voice.speaker, "say", lambda text, _face=None: spoken.append(text))
    monkeypatch.setattr(voice, "mode", "conversation")
    monkeypatch.setattr(voice, "conversation_id", None)
    monkeypatch.setattr(voice, "_reply", None)
    started = []

    async def slow(_choices, messages, _tools, *_):
        started.append(messages[-1]["content"])
        yield "model", router.Choice("ollama", "local", True)
        await asyncio.sleep(0.05 if len(started) == 3 else 30)
        yield "text", "It is nine, Chief."
    monkeypatch.setattr(router, "stream", slow)
    for question in ("what is the time", "tell me the time", "time please"):
        voice.heard(question, "en")
        await asyncio.sleep(0.1)
    await asyncio.wait_for(voice._reply, 5)
    assert started[-1].endswith("time please") and len(started) == 3
    assert [s for s in spoken if s] == ["It is nine, Chief."]  # and never "I'm still working"


async def test_a_long_job_survives_talking_and_the_question_is_answered_after(ai, monkeypatch):
    voice, spoken, order = main.engine, [], []
    monkeypatch.setattr(voice.speaker, "say", lambda text, _face=None: spoken.append(text))
    monkeypatch.setattr(voice, "mode", "conversation")
    monkeypatch.setattr(voice, "conversation_id", conversation())
    monkeypatch.setattr(voice, "_reply", None)

    async def chat(_conversation, text, **_options):
        await asyncio.sleep(0.2)
        order.append(text)
        return "ok"
    monkeypatch.setattr(orchestrator, "chat", chat)
    monkeypatch.setattr(orchestrator, "planned", {voice.conversation_id})
    voice.heard("build my website and then check it", "en")
    await asyncio.sleep(0.05)
    voice.heard("what time is it", "en")
    voice.heard("what is the date", "en")
    await asyncio.wait_for(voice._reply, 5)
    assert order == ["build my website and then check it", "what is the date"]
    assert sum("One moment" in s for s in spoken) == 1


@pytest.mark.parametrize("name,hint,level", [("get_git_deployment_context", None, 2), ("list_deployments", None, 2), ("deploy_to_vercel", None, 4), ("getRuntimeLogs", None, 2),
    ("create_project", True, 4), ("delete_env", None, 5), ("execute_sql", None, 4), ("buy_domain", None, 5), ("search_paid_invoices", True, 2), ("mystery", None, 4)])
def test_service_tools_get_the_right_level(name, hint, level):
    from app.connections.hub import level_of
    assert level_of({"name": name, "annotations": {} if hint is None else {"readOnlyHint": hint}}) == level


async def test_a_misheard_service_name_still_opens_its_page(service, monkeypatch):
    from app.security.gateway import Context
    _fake, _keys, hub = service
    asked = []

    async def connect(found, speak=False):
        asked.append(found.id)
        return "ok"
    monkeypatch.setattr(hub.hub, "connect", connect)
    for text in ("connect to my varcel account", "connect to notions", "connect to the projector"):
        await hub.connect_directly(text, Context())
    assert asked == ["vercel", "notion"]


# --- expressions ---
def test_face_tags_are_removed_even_when_split_between_pieces():
    from app.core.faces import Stream, split
    assert split("<face:sad>Sorry, Chief.") == ("sad", "Sorry, Chief.")
    assert split("a < b and <b>bold</b>") == (None, "a < b and <b>bold</b>")
    assert split("<face:evil>hi") == (None, "hi")
    stream, seen, shown = Stream(), [], ""
    for piece in ("<fa", "ce:neu", "tral> Why? 1 <", " 2. ", "<face:laugh>Ha", "!"):
        mood, text = stream.feed(piece)
        seen += [mood] if mood else []
        shown += text
    assert seen == ["neutral", "laugh"] and shown == "Why? 1 < 2. Ha!"


async def test_the_chosen_face_travels_with_each_spoken_sentence_and_is_never_shown(ai, monkeypatch):
    said = []
    monkeypatch.setattr(main.engine.speaker, "say", lambda text, face=None: said.append((text.strip(), face)))
    monkeypatch.setattr(main.engine, "mode", "conversation")
    monkeypatch.setattr(main.engine, "conversation_id", conversation())
    monkeypatch.setattr(main.engine, "_reply", None)
    ai([("text", "<face:neu"), ("text", "tral>Why do cats hate rain? "), ("text", "They fear the poodles. <face:laugh>Poodles! ")])
    main.engine.heard("tell me a joke", "en")
    await main.engine._reply
    assert [s for s in said if s[0]] == [("Why do cats hate rain?", "neutral"), ("They fear the poodles.", "neutral"), ("Poodles!", "laugh")]
    with db() as s:
        stored = s.get(Conversation, main.engine.conversation_id).messages[-1].content
    assert stored == "Why do cats hate rain? They fear the poodles. Poodles!"


# --- downloading the local model ---
async def test_the_local_model_can_be_downloaded_by_asking(ai, monkeypatch):
    from app.core import brain, power
    set_pref("brain", "claude")
    with db() as s:
        s.delete(s.scalar(select(AIModel).where(AIModel.name == "local")))

    async def yes():
        return True

    async def nothing():
        pass

    def pull(request):
        assert json.loads(request.content)["model"] == brain.MODEL
        with db() as s:
            s.add(AIModel(provider_id=s.scalar(select(AIProvider.id).where(AIProvider.name == "ollama")), name=brain.MODEL, capabilities=["tools"]))
        lines = [{"status": "pulling"}, *({"total": 2_700_000_000, "completed": 270_000_000 * n} for n in range(11)), {"status": "success"}]
        return httpx.Response(200, text="\n".join(map(json.dumps, lines)))
    monkeypatch.setattr(power, "start_ollama", yes)
    monkeypatch.setattr(brain, "warm", nothing)
    monkeypatch.setattr("httpx.AsyncClient", lambda **k: REAL_CLIENT(transport=httpx.MockTransport(pull)))
    said = []
    monkeypatch.setattr(main.engine.speaker, "say", lambda text, _face=None: said.append(text))
    assert "download local model" in await orchestrator.chat(conversation(), "switch to local model")
    assert "downloading" in await orchestrator.chat(conversation(), "yes, download the local model")
    await asyncio.gather(*power._jobs)
    assert "I'm using it now" in said[-1] and router.candidates("fast")[0].model == brain.MODEL
    set_pref("brain", "local")


# --- switching brains by asking ---
@pytest.mark.parametrize("text,brain", [("switch to local model", "local"), ("switch to loacl brain", "local"), ("Hey cyber cat, change to your local brain please", "local"),
    ("run Ollama and switch to local model", "local"), ("use Ollama", "local"), ("go offline", "local"), ("switch back to Claude", "claude"), ("Switch to cloud model.", "claude"),
    ("switch to hacker mode", None), ("what is a local model", None), ("upload it to the cloud", None), ("start a local server", None), ("use local storage in my app", None)])
def test_brain_phrases(text, brain):
    from app.core.brain import parse
    assert parse(text) == brain


async def test_a_used_up_claude_limit_can_be_escaped_by_voice(ai, monkeypatch):
    from app.core import power
    set_pref("brain", "claude")
    ai(ProviderError("Claude: You've hit your limit \u00b7 resets 3:45pm (Asia/Calcutta)"))
    said = []
    reply = await orchestrator.chat(conversation(), "what is the time", on_text=said.append)
    assert "limit is used up" in reply and "It resets 3:45pm." in reply and "switch to local model" in reply and "face:sad" in said[-1]

    answers = [False, True]

    async def start():
        return answers.pop(0)

    async def nothing():
        pass
    monkeypatch.setattr(power, "start_ollama", start)
    monkeypatch.setattr("app.core.brain.warm", nothing)
    assert "couldn't switch" in await orchestrator.chat(conversation(), "switch to local model")
    assert router.candidates("fast")[0].provider == "claude"  # unchanged when it does not work
    assert "local model" in await orchestrator.chat(conversation(), "switch to local model")
    assert router.candidates("fast")[0].provider == "ollama"
    set_pref("brain", "local")


async def test_a_small_local_model_gets_short_instructions_and_cannot_loop(ai):
    with db() as s:
        s.scalar(select(AIModel).where(AIModel.name == "local")).name = "qwen3.5:2b"
    again = [("tool", {"id": "1", "name": "list_tasks", "args": {}})]
    add = [("tool", {"id": "1", "name": "add_task", "args": {"title": "Call Amma"}})]
    fake = ai([("text", "Hello Chief")], again, again, [("text", "You have no tasks, Chief.")], add, again, again, again)
    await orchestrator.chat(conversation(), "how are you", on_text=lambda _t: None)
    assert await orchestrator.chat(conversation(), "remind me what my tasks are") == "You have no tasks, Chief."
    assert await orchestrator.chat(conversation(), "remind me to call Amma") == "That's done, Chief."
    small_talk, _first, _second, last = fake.seen[:4]
    assert len(small_talk[1][0]["content"]) < 1200 and "face:" not in small_talk[1][0]["content"] and small_talk[2] == []
    assert last[2] == []


# --- everyday helpers ---
@pytest.mark.parametrize("text,tool,args", [("what's the weather in Chennai today?", "weather", {"place": "Chennai"}), ("weather", "weather", {"place": ""}),
    ("tell me the latest news about cricket", "news", {"topic": "cricket"}), ("give me my daily briefing", "daily_briefing", {}),
    ("set the volume to 40%", "set_volume", {"percent": 40}), ("skip this song", "music_control", {"action": "next"})])
def test_everyday_requests_need_no_model(text, tool, args):
    from app.computer.everyday import parse
    assert parse(text) == (tool, args)


@pytest.mark.parametrize("text", ["build a weather app", "write news about my shop", "set volume to 400", "will the weather ruin my trip to Ooty and what should I pack"])
def test_bigger_everyday_requests_go_to_the_assistant(text):
    from app.computer.everyday import parse
    assert parse(text) is None


async def test_play_opens_the_first_video_or_falls_back_to_results(ai, monkeypatch):
    from app.computer import everyday, sites
    page, opened = ['x"videoRenderer":{"videoId":"abcdefghijk","t":1,"title":{"runs":[{"text":"Lofi \\u0026 chill"}]}}'], []
    monkeypatch.setattr(gateway, "stopped", False)
    monkeypatch.setattr("httpx.AsyncClient", lambda **k: REAL_CLIENT(transport=httpx.MockTransport(lambda _r: httpx.Response(200, text=page[0]))))
    monkeypatch.setattr(sites.adapter, "open_url", lambda url, browser: opened.append((url, browser)), raising=False)
    assert everyday.adapter is sites.adapter
    assert await orchestrator.chat(conversation(), "play lofi on youtube in brave") == "Playing Lofi & chill, Chief."
    page[0] = "nothing"
    await orchestrator.chat(conversation(), "play lofi on youtube")
    assert opened == [("https://www.youtube.com/watch?v=abcdefghijk", "Brave Browser"), ("https://www.youtube.com/results?search_query=lofi", None)]


# --- listening while talking ---
def test_our_own_echo_is_ignored_but_chief_is_noticed():
    from app.voice.engine import Echo
    rng, echo = np.random.default_rng(0), Echo()
    own = np.abs(rng.normal(0.12, 0.05, 400))

    def expected(i):
        return float(own[max(0, i - 15):i + 1].max())
    assert not any(echo.someone_else(own[max(0, i - 6)] * 0.2 + 0.005, expected(i), 0.005) for i in range(300))
    assert any(echo.someone_else(own[i - 6] * 0.2 + 0.09, expected(i), 0.005) for i in range(300, 340))


async def test_speech_is_held_and_continues_from_the_same_place(tmp_path, monkeypatch):
    import time
    import wave

    from app.voice.engine import Speaker
    with wave.open(str(tmp_path / "a.wav"), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(bytes(32000 * 3))
    played = []

    class Player:
        def __init__(self, path):
            with wave.open(path) as f:
                self.length = f.getnframes() / f.getframerate()
            played.append(self.length)
            self.killed = asyncio.Event()

        async def wait(self):
            await asyncio.wait({asyncio.create_task(self.killed.wait())}, timeout=0 if len(played) > 1 else 5)

        def kill(self):
            self.killed.set()

    async def start(*argv, **_options):
        return Player(argv[-1])
    monkeypatch.setattr("app.voice.engine.asyncio.create_subprocess_exec", start)
    speaker = Speaker()
    job = asyncio.create_task(speaker._play(tmp_path / "a.wav", "The weather is fine today"))
    await asyncio.sleep(1)
    speaker.hold()
    await asyncio.sleep(0.1)
    assert len(played) == 1 and not job.done()
    assert speaker.said("weather is fine") and not speaker.said("open the calendar")
    speaker.carry_on()
    await asyncio.wait_for(job, 3)
    assert len(played) == 2 and 2.2 < played[1] < 2.8 and speaker.expected(time.monotonic()) == 0


async def test_words_spoken_during_an_answer_do_not_cut_it_off(ai, monkeypatch):
    voice, order, stopped = main.engine, [], []
    monkeypatch.setattr(voice.speaker, "say", lambda *_a: None)
    monkeypatch.setattr(voice.speaker, "stop", lambda: stopped.append(1))
    monkeypatch.setattr(voice, "mode", "conversation")
    monkeypatch.setattr(voice, "conversation_id", conversation())
    monkeypatch.setattr(voice, "_reply", None)

    async def chat(_conversation, text, **_options):
        await asyncio.sleep(0.1)
        order.append(text)
        return "ok"
    monkeypatch.setattr(orchestrator, "chat", chat)
    voice.heard("tell me a story", "en")
    await asyncio.sleep(0.02)
    stopped.clear()
    voice.heard("and open WhatsApp", "en", during=True)
    await asyncio.wait_for(voice._reply, 3)
    assert order == ["tell me a story", "and open WhatsApp"] and not stopped
    voice.heard("stop", "en", during=True)
    assert stopped


# --- WhatsApp by chat name ---
@pytest.mark.parametrize("text,found", [
    ("Open WhatsApp and open the chat. Let's meet and type hi.", ("Let's meet", "hi", False)), ("open whatsapp and go to the chat with Ravi", ("Ravi", "", False)),
    ("send good night to Amma on WhatsApp", ("Amma", "good night", True)), ("message Ravi on WhatsApp that I will be late", ("Ravi", "I will be late", True)),
    ("open Ravi's chat in whatsapp", ("Ravi", "", False)), ("Open WhatsApp and send high note to me.", ("me", "hi", True)), ("open WhatsApp and send see you soon to Ravi", ("Ravi", "see you soon", True)), ("open WhatsApp", None), ("build a whatsapp clone", None)])
def test_whatsapp_requests_need_no_model(text, found):
    from app.connections.whatsapp import parse
    got = parse(text)
    assert (tuple(got.values()) if got else None) == found


async def test_whatsapp_chooses_the_right_chat_and_asks_before_sending(ai, monkeypatch):
    from app.connections import whatsapp
    from app.security.gateway import Context, Denied
    rows = [("Ravi Kumar, see you, 10:30", 1), ("Ravi, ok, Yesterday", 2), ("Lets Meat, photo", 3)]
    assert [whatsapp.choose(n, rows)[0] for n in ("ravi", "Ravi kumar", "Let's meet", "Priya")] == [2, 1, 3, None]
    own = ("Naveen (You), hi, 10:30", 4)
    assert whatsapp.choose("me", [*rows, own])[0] == 4 and whatsapp.choose("myself", rows)[0] is None
    monkeypatch.setattr(whatsapp, "IS_MAC", True)
    monkeypatch.setattr(gateway, "stopped", False)
    worked = []
    monkeypatch.setattr(whatsapp, "_work", lambda args: worked.append(args.chat) or "ok")
    job = asyncio.create_task(gateway.execute("whatsapp_chat", {"chat": "Ravi", "text": "hi", "send": True}, Context()))
    await asyncio.sleep(0.05)
    assert not worked
    gateway.decide(next(iter(gateway._waiting)), False)
    with pytest.raises(Denied):
        await job
    assert not worked


# --- pages of System Settings ---
@pytest.mark.parametrize("text,found", [
    ("So, what's up? Open settings and type storage and open the storage and tell me how many available storage in that.", ("storage", True)),
    ("open wifi settings", ("wi-fi", False)), ("open settings and go to accessibility", ("accessibility access", False)), ("open storage and tell me how much is left", ("storage", True)),
    ("open settings", None), ("open the settings file in my storage folder", None), ("open sound settings and turn off alerts", None), ("add dark mode settings to my website", None)])
def test_settings_pages_open_without_a_model(text, found):
    from app.computer.settings import parse
    assert parse(text) == found


# --- looking at the screen ---
@pytest.mark.parametrize("text,yes", [("what is on my screen", True), ("look at my screen and tell me the answer", True), ("can you see my screen", True), ("what am I looking at", True),
    ("explain the error on my screen", True), ("look", True), ("okay, look again.", True), ("look up cats", False), ("open YouTube on my screen", False), ("build a login screen", False), ("see you tomorrow", False)])
def test_screen_requests(text, yes):
    from app.computer import look
    assert look.wanted(text) is yes


async def test_the_screen_is_looked_at_only_when_asked(ai, monkeypatch):
    from app.computer import look
    set_pref("brain", "local")
    monkeypatch.setattr(gateway, "stopped", False)
    taken = []
    monkeypatch.setattr(look, "take", lambda: taken.append(1) or ("UE5H", "Safari"))
    fake = ai([("text", "You are reading about cats.")], [("text", "Hello")])
    assert "cats" in await orchestrator.chat(conversation(), "what is on my screen")
    last = fake.seen[0][1][-1]
    assert last["images"] == ["UE5H"] and "Safari" in last["content"]
    await orchestrator.chat(conversation(), "hello there")
    assert taken == [1]

    def refused():
        raise PermissionError("macOS must allow me")
    monkeypatch.setattr(look, "take", refused)
    assert "can't see your screen yet" in await orchestrator.chat(conversation(), "what is on my screen")


# --- quick commands ---
@pytest.mark.parametrize("text,page", [("create a new page", ("", "")), ("Open Notion and create a new page.", ("", "")), ("create a new page in notion called Exam plan", ("Exam plan", "")),
    ("I told to create a new page called Ideas and write buy milk", ("Ideas", "buy milk")), ("open notion", None), ("create a login page for my website", None), ("make a page about cats in html", None)])
def test_new_notion_page_phrases(text, page):
    from app.connections.notion import parse
    got = parse(text)
    assert (tuple(got.values()) if got else None) == page


def test_only_complete_harmless_commands_start_during_a_pause(monkeypatch):
    from app.computer import apps
    from app.core.instant import ready
    monkeypatch.setattr(apps, "installed", lambda: {"notion": "Notion", "whatsapp": "WhatsApp"})
    assert all(map(ready, ["Open Notion.", "I told two open notions.", "create a new page", "set volume to 40", "open YouTube"]))
    assert not any(map(ready, ["open WhatsApp and", "send hi to Ravi on WhatsApp", "what is the capital of France", "create a new page called", ""]))


def test_the_chat_can_be_named_after_a_pause():
    from app.connections.whatsapp import parse
    assert parse("And open the chat Ravi and type hi.") == {"chat": "Ravi", "text": "hi", "send": False}


def test_work_moves_to_a_new_process_when_access_is_not_seen(monkeypatch):
    import os

    from app.computer import adapters
    monkeypatch.setattr(adapters, "IS_MAC", True)
    for seen in (True, False):
        monkeypatch.setattr(adapters.adapter, "permissions", lambda seen=seen: {"accessibility": seen}, raising=False)
        assert (int(adapters.with_access(os.getenv, "PATH") is not None), adapters.with_access(os.getpgid, 0) == os.getpgid(0)) == (1, True)
