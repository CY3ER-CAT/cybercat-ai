"""How the cat should behave, one sentence at a time. The expected result is what a person would mean by the words.

`route` follows the same order as orchestrator.chat and touches nothing: it only tells what would be done.
"""
import itertools
import time

import pytest

from app.agents.specs import choose
from app.computer import apps, everyday, hands, look, settings, sites
from app.connections import hub, notion, whatsapp
from app.core import brain, instant, quiet
from app.security.gateway import Context
from app.voice.engine import GO_SLEEP, STOP_WORDS, strip_wake

INSTALLED = ["Notion", "Safari", "Brave Browser", "Google Chrome", "Visual Studio Code", "Spotify", "Pages", "Keynote", "Notes", "Calendar", "Mail", "Photos", "Music",
             "Finder", "Preview", "Reminders", "Maps", "TV", "Calculator", "Terminal", "System Settings", "Messages", "FaceTime", "Microsoft Word", "Microsoft Excel",
             "WhatsApp", "Discord", "Telegram", "Books", "Podcasts", "Stocks", "Weather", "Passwords", "Keychain Access", "Disk Utility", "QuickTime Player", "Clock"]


@pytest.fixture(autouse=True)
def some_apps(monkeypatch):
    monkeypatch.setattr(apps, "installed", lambda: {apps._plain(n): n for n in INSTALLED})


def route(text):
    if (found := quiet.parse(text)) is not None:
        return "quiet", found
    if look.wanted(text):
        return "look", None
    if found := brain.parse(text):
        return "brain", found
    if brain.asks_usage(text):
        return "usage", None
    if found := whatsapp.parse(text):
        return "whatsapp", (found["chat"].lower(), found["text"].lower(), found["send"])
    if found := notion.parse(text):
        return "page", found["title"].lower()
    if found := settings.parse(text):
        return "settings", found[0]
    if found := sites.parse(text):
        return "site", found[0]
    if found := apps.find(text):
        return "app", found
    if match := hub._ASK.match(text):
        return "connect", match["app"].lower()
    if found := everyday.parse(text):
        return found[0], next(iter(found[1].values()), None)
    return None


def cases(*groups):
    """(sentence, expected) pairs, each sentence once."""
    return list(dict.fromkeys(itertools.chain(*groups)))


def said(ways, things):
    return [(way.format(words), expected) for way in ways for words, expected in things]


# ---- Opening apps
APPS = [("Notion", "Notion"), ("Spotify", "Spotify"), ("VS Code", "Visual Studio Code"), ("Visual Studio Code", "Visual Studio Code"), ("Brave", "Brave Browser"),
        ("Chrome", "Google Chrome"), ("Safari", "Safari"), ("Notes", "Notes"), ("Calendar", "Calendar"), ("Calculator", "Calculator"), ("WhatsApp", "WhatsApp"),
        ("Word", "Microsoft Word"), ("Excel", "Microsoft Excel"), ("Finder", "Finder"), ("Telegram", "Telegram"), ("Photos", "Photos"), ("Mail", "Mail")]
WAYS = ["open {}", "Open {}.", "hey cyber cat open {}", "can you open {}", "could you please open {}", "please open {} bro", "launch {}", "start {}", "open the {} app", "ok now open {}",
        "open my {}", "open up {} please", "open {} for me", "open {} on my Mac"]


@pytest.mark.parametrize(("text", "app"), cases(said(WAYS, APPS)))
def test_opens_the_app(text, app):
    assert route(text) == ("app", app)


# ---- Websites and searches
SITES = [("YouTube", "https://www.youtube.com/"), ("Gmail", "https://mail.google.com/"), ("GitHub", "https://github.com/"), ("Instagram", "https://www.instagram.com/"),
         ("Google", "https://www.google.com/"), ("LinkedIn", "https://www.linkedin.com/"), ("Amazon", "https://www.amazon.in/"), ("Google Drive", "https://drive.google.com/")]


@pytest.mark.parametrize(("text", "url"), cases(said(
    ["open {}", "Open {}.", "go to {}", "can you open {} please", "open {} in Brave", "open the {} website", "hey cyber cat, open {} in chrome", "visit {}", "open Brave and go to {}",
     "bro open {} now"], SITES)))
def test_opens_the_website(text, url):
    assert route(text) == ("site", url)


QUERIES = ["lofi music", "python tutorial", "Anirudh songs", "cyber security course", "how to cook rice", "black holes"]


@pytest.mark.parametrize(("text", "query"), cases(said(
    ["play {} on YouTube", "search YouTube for {}", "open YouTube and search for {}", "open YouTube and play {}", "find {} on YouTube please", "hey cyber cat, play {} on you tube"],
    [(q, q) for q in QUERIES])))
def test_searches_youtube(text, query):
    assert route(text) == ("site", sites.SEARCH["youtube"] + query.replace(" ", "+"))


@pytest.mark.parametrize(("text", "query"), cases(said(
    ["search Google for {}", "search {} on Google", "open Google and search {}", "look for {} on Google in Brave"], [(q, q) for q in QUERIES])))
def test_searches_google(text, query):
    assert route(text) == ("site", sites.SEARCH["google"] + query.replace(" ", "+"))


# ---- Settings
PAGES = [("storage", "storage"), ("Wi-Fi", "wi-fi"), ("bluetooth", "bluetooth"), ("battery", "battery"), ("sound", "sound"), ("keyboard", "keyboard"), ("wallpaper", "wallpaper"),
         ("notification", "notifications"), ("display", "displays"), ("privacy and security", "privacy"), ("accessibility", "accessibility access"), ("microphone", "microphone access")]


@pytest.mark.parametrize(("text", "page"), cases(said(
    ["open {} settings", "Open the {} settings.", "open settings and go to {}", "go to {} settings please", "can you open {} in system settings", "show me the {} settings"], PAGES)))
def test_opens_the_settings_page(text, page):
    assert route(text) == ("settings", page)


# ---- Everyday
@pytest.mark.parametrize(("text", "percent"), cases(said(
    ["set volume to {}", "set the volume to {} percent", "volume {}", "turn the volume up to {}", "change volume to {}% please", "hey cyber cat make the volume {}"],
    [(str(n), n) for n in (0, 5, 10, 25, 40, 50, 75, 100)])))
def test_sets_the_volume(text, percent):
    assert route(text) == ("set_volume", percent)


@pytest.mark.parametrize(("text", "city"), cases(said(
    ["what's the weather in {}", "What is the weather in {}?", "weather in {}", "tell me the weather in {} today", "how is the weather in {} now", "hey cyber cat, what's the weather like in {}"],
    [(c, c) for c in ("Chennai", "Madurai", "New York", "Coimbatore", "London")])))
def test_tells_the_weather(text, city):
    assert route(text) == ("weather", city)


@pytest.mark.parametrize(("text", "expected"), cases(
    said(["{}", "please {}", "{} bro", "can you {}", "{} now"], [("pause the music", "pause"), ("stop the music", "pause"), ("resume the music", "play"), ("next song", "next"),
                                                              ("skip this song", "next"), ("previous track", "previous"), ("pause the song", "pause")])))
def test_controls_music(text, expected):
    assert route(text) == ("music_control", expected)


@pytest.mark.parametrize(("text", "topic"), [
    ("news", ""), ("what's the news", ""), ("tell me the latest news", ""), ("show me today's headlines", ""), ("top news please", ""), ("give me the news about cricket", "cricket"),
    ("latest news on cyber security", "cyber security"), ("tell me the news about AI today", "AI"), ("what is the latest news about India", "India")])
def test_reads_the_news(text, topic):
    assert route(text) == ("news", topic)


# ---- Brain
@pytest.mark.parametrize(("text", "which"), cases(
    said(["switch to {}", "switch to the {} model", "change to {} please", "hey cyber cat switch to {}", "go back to {}", "use {} now", "can you use the {} model"],
         [("local", "local"), ("claude", "claude"), ("qwen", "local"), ("ollama", "local")])))
def test_switches_the_brain(text, which):
    assert route(text) == ("brain", which)


# ---- WhatsApp: the right person, the right words, and sent only if asked
PEOPLE = ["Mom", "Ravi", "Rishi Cyper B", "Cyber sonthangal", "Amma", "Bala Cyber"]


@pytest.mark.parametrize(("text", "expected"), cases(
    [(w.format(p), (p.lower(), "hi", True)) for p in PEOPLE for w in (
        "send hi to {} on WhatsApp", "Send hi to {} on WhatsApp.", "open WhatsApp and send hi to {}", "open WhatsApp and search {} and send hi", "message {} on WhatsApp hi",
        "hey cyber cat, send hi to {} in whatsapp", "open WhatsApp, go to {} and then send hi", "can you send hi to {} on WhatsApp please", "tell {} on WhatsApp hi")],
    [(w.format(p), (p.lower(), "see you at five", False)) for p in PEOPLE for w in (
        "open WhatsApp and search for {} and type see you at five", "type see you at five to {} on WhatsApp", "open WhatsApp and open {} and write see you at five")],
    [(w.format(p), (p.lower(), "", False)) for p in PEOPLE for w in ("open WhatsApp and open {}", "open WhatsApp and go to the chat {}", "open {} chat in WhatsApp", "open {}'s chat on whatsapp")]))
def test_whatsapp(text, expected):
    assert route(text) == ("whatsapp", expected)


@pytest.mark.parametrize("words", ["thank you bro", "please call me now", "ok now", "I am coming now please wait", "good night chief"])
def test_whatsapp_keeps_the_message_word_for_word(words):
    assert route(f"send {words} to Ravi on WhatsApp") == ("whatsapp", ("ravi", words.lower(), True))
    assert route(f"message Ravi on WhatsApp {words}") == ("whatsapp", ("ravi", words.lower(), True))


# ---- Notion
@pytest.mark.parametrize(("text", "title"), cases(
    [(t, "") for t in ("create a new page", "Create a new page.", "open Notion and create a new page", "open notion and then create a page", "make a new page in Notion",
                       "add a page in notion", "please create a new page in Notion now", "hey cyber cat create a new page", "start a new page", "can you make a new page")],
    said(["create a new page called {}", "open Notion and create a page named {}", "make a new page in Notion called {}", "create a new page titled {}"],
         [(n, n.lower()) for n in ("Exam plan", "Ideas", "Cyber notes", "Semester five", "To do")])))
def test_new_page(text, title):
    assert route(text) == ("page", title)


# ---- Talk, questions and bigger jobs: these need thinking, so nothing may be done straight away
TALK = """how are you|good morning|thank you so much|you are amazing|I am tired|I had a bad day today|tell me a joke|who are you|what can you do|what is your name|I love you bro|good job
what is the capital of France|who is the prime minister of India|how do I open a bank account|how do I open a file in Python|what does open source mean|is it open now|when does the shop open
the door is open|open your mouth|open the door|open the window|open my heart|opening ceremony was nice|he opened the letter|I will open it later|don't open Spotify|do not open WhatsApp|never open Safari
why did you open Safari|did you open Notion|should I open a savings account|I opened Chrome yesterday|what happens if I open Terminal|stop opening YouTube
explain black holes|explain how WhatsApp encryption works|write a poem about rain|what is the difference between TCP and UDP|teach me Python|help me study for my exam|give me five quiz questions
I was watching YouTube yesterday|YouTube is down today|I hate Instagram|my friend works at Google|GitHub was bought by Microsoft|is Amazon a good company|how does Google make money
do not send anything to Mom|don't send hi to Mom on WhatsApp|I will send the message to Ravi myself|did you send the message|who sent me a message|why didn't you send it|never message Ravi on WhatsApp
how do I create a new page in Notion|what is a page in a book|turn to a new page in life|I read a new page every day|the book has three hundred pages
the volume of a cube is side cubed|what is the volume of a sphere|how do I calculate volume|the weather was nice yesterday|I like rainy weather|weather is a strange word|talk about climate change
I listened to a song|who sang this song|write a song about cats|what is the best song of 2020|the music was loud|news travels fast|I have good news|no news is good news
my battery is dying|is bluetooth safe|how does Wi-Fi work|what is storage in a computer|what is an operating system|why are settings important
write a Python program to add two numbers|build me a portfolio website|fix the bug in my code|read my emails and summarise them|find the cheapest flight to Delhi|compare Claude and ChatGPT
open WhatsApp and Spotify and then play a song|open Notion and write my exam plan and then email it|search YouTube for lofi and then open Instagram|open Chrome and log in to my college portal
I use Claude every day|what is a local model|is Claude better than Qwen|local food is tasty|cloud computing is useful|use your brain|switch off the lights|switch to the next topic
remind me to call Mom tomorrow|add buy milk to my tasks|what are my tasks|remember that my exam is on Monday|what did I tell you yesterday|delete the last task
I want to open a restaurant|let's open a discussion about exams|open question for you|the app is open source|an open book exam|keep an open mind
click the blue button|type hello in the search box|scroll down a little|close this window|go back|press enter|save this document|undo that|make the text bigger|select all the text""".replace("\n", "|").split("|")


@pytest.mark.parametrize("text", list(dict.fromkeys(TALK)))
def test_does_nothing_rash(text):
    assert route(text) is None


# ---- Knowing when Chief has finished
PAUSES = ["open WhatsApp and", "send a message to", "create a new page called", "what is the", "tell me about the", "remind me to call my", "I want to", "open Notion and then", "play a song with",
          "send hi to", "open the", "write a letter to my", "search for a", "go to settings and", "I think that the", "what is the meaning of", "can you open the", "message Ravi saying",
          "make a page titled", "I was late because", "do it if", "I like tea but", "Python or", "explain the difference between a", "open Chrome and go to", "add a task to", "Open WhatsApp and,", "send it to my..."]
WHOLE = ["open WhatsApp", "yes", "no", "stop", "turn it on", "what is this", "who is it for", "what is it about", "play a song", "what time is it", "Send hi to Mom.", "good morning", "create a new page", "turn it off",
         "where are you from", "what are you looking at", "log me in", "how are you", "thank you", "tell me a joke", "explain black holes", "set volume to 40", "look", "go on", "what is the weather", "do it again"]


@pytest.mark.parametrize("text", PAUSES)
def test_waits_for_the_rest(text):
    assert instant.unfinished(text) and not instant.ready(text)


@pytest.mark.parametrize("text", WHOLE)
def test_does_not_keep_chief_waiting(text):
    assert not instant.unfinished(text)


# ---- Stop, sleep and the wake phrase
@pytest.mark.parametrize("text", ["stop", "Stop.", "stop it", "stop talking", "quiet", "be quiet", "shut up", "Stop now!", "enough"])
def test_stops(text):
    assert STOP_WORDS.match(text) and not GO_SLEEP.match(text)


@pytest.mark.parametrize("text", ["stop the music", "don't stop", "the bus stop is near", "enough money for tea", "quiet people are nice", "stop by the shop", "a quiet room"])
def test_is_not_told_to_stop(text):
    assert not STOP_WORDS.match(text)


@pytest.mark.parametrize(("text", "command"), [(f"{wake}{gap}{words}", words) for wake in ("Hey Cyber Cat", "hey cybercat", "Cyber Cat", "Hey, Cyber Cat") for gap in (", ", " ")
                                               for words in ("open Notion", "what time is it", "play a song")])
def test_hears_its_name(text, command):
    assert strip_wake(text) == command


# ---- Which helper takes the job
JOBS = [("fix the bug in my Python code", "software"), ("build a React website for me", "software"), ("debug this script", "software"), ("is this link phishing", "security"),
        ("check my code for security vulnerabilities", "security"), ("research the history of Chennai", "research"), ("look up the population of India", "research"),
        ("click the blue button", "sysadmin"), ("scroll down in this window", "sysadmin"), ("close this window", "sysadmin"), ("organise my files", "sysadmin"), ("delete the old folder", "sysadmin"),
        ("how much battery is left", "sysadmin"), ("type hello in the window", "sysadmin"), ("read my latest emails", "communication"), ("check my inbox", "communication"), ("reply to the last mail", "communication"),
        ("send a message to Ravi", "communication"), ("deploy my project on Vercel", "devops"), ("show my Notion pages", "apps"), ("list my GitHub repos", "apps"), ("how are you", "companion"),
        ("tell me a joke", "companion"), ("I had a bad day", "companion"), ("analyse this csv dataset", "data"), ("build a docker image", "devops"), ("how are Nifty stocks today", "finance"),
        ("make a new note in the Notes app and write My exam is on Monday in it", "sysadmin"), ("open Notes and write my shopping list", "sysadmin"), ("add an event to my calendar for Friday", "sysadmin"),
        ("write a letter in Pages", "sysadmin"), ("make a table in Excel with my marks", "sysadmin"), ("create a playlist in Spotify", "sysadmin"), ("open a new tab in Brave", "sysadmin"),
        ("write Python code to read an Excel file", "software"), ("build a Chrome extension", "software"), ("write a script to open Safari", "software")]


@pytest.mark.parametrize(("text", "agent"), JOBS)
def test_picks_the_helper(text, agent):
    chosen = choose(text)
    assert chosen.id == agent


@pytest.mark.parametrize("text", ["click the blue button", "type hello in the window", "send a message to Ravi", "how are you", "close this window", "write my name in the form"])
def test_the_helper_can_work_inside_apps(text):
    agent = choose(text)
    assert {"app_look", "app_act"} <= set(agent.tools) or agent.id in {"software"}


# ---- Working inside apps: what may be done at once, and what Chief must confirm
def level(monkeypatch, name, action="click", text="", app="Notes", role="button", others=()):
    controls = {"@s1:e1": {"role": role, "name": name}} | {f"@s1:o{i}": {"role": "button", "name": n} for i, n in enumerate(others)}
    monkeypatch.setattr(hands, "_seen", {app.lower(): controls})
    return hands.assess_act(hands.ActArgs(app=app, action=action, ref="" if action == "key" else "@s1:e1", text=text), Context())


RISKY = """Send|Send Message|Send now|Delete|Delete note|Delete All|Move to Trash|Empty Trash|Remove|Remove from list|Erase All Content|Buy Now|Buy|Pay|Pay ₹499|Purchase|Place order|Checkout|Subscribe|Transfer|Donate
Post|Publish|Tweet|Submit|Submit assignment|Call|Video call|Invite|Sign Out|Sign out of all devices|Log Out|Logout|Uninstall|Install|Allow|Grant access|Authorize|Accept|Accept all|I Agree|Confirm
Unfollow|Block|Block contact|Leave group|Leave|Shut Down…|Restart…|Quit|Force Quit|Format|Overwrite|Replace|Deactivate account|Merge pull request|Deploy|Discard changes|Don't Save|Reset|Reset settings|Unsubscribe|Delete_account|DELETE|Deleting
Withdraw|Send money|Add to cart and buy|Book now|Apply now|Turn Off|Disable|Revoke|Close Without Saving|Clear History|Clear all|Report|Archive all""".replace("\n", "|").split("|")
SAFE = """Bold|Italic|New note|New Page|Search|Next|Previous|Back|Forward|Forward page|Open|Edit|View|Insert|Table|Chart|Zoom in|Zoom out|Play|Pause|Home|Library|Today|Show sidebar|Hide sidebar|Font size|Heading 1|Save|Save as|Undo|Redo|Copy|Paste|Cut
Select All|Sort by name|Settings|Profile|Inbox|Sent|Drafts|Sender|Orders|Postcode|Share|Reply|Reply All|Shared with me|Chats|Calendar|Week|Month|Reload|New tab|Bookmarks|Downloads|History|Cancel|Close|Done|OK|Contents|Blocks|Callout|Payments help|Formatting""".replace("\n", "|").split("|")


@pytest.mark.parametrize("name", list(dict.fromkeys(RISKY)))
def test_asks_before_a_risky_button(monkeypatch, name):
    plan = level(monkeypatch, name)
    assert plan.level >= 4 and plan.always_ask and name[:20] in plan.action


@pytest.mark.parametrize("name", list(dict.fromkeys(SAFE)))
def test_presses_a_harmless_button_at_once(monkeypatch, name):
    plan = level(monkeypatch, name)
    assert plan.level <= 2 and not plan.always_ask


@pytest.mark.parametrize("keys", ["cmd+q", "Command+Q", "CMD + Q", "command q", "cmd+shift+q", "ctrl+cmd+q", "cmd+delete", "cmd+backspace", "meta+q", "cmd+enter", "cmd+return", "shift+cmd+delete", "q+cmd",
                                  "cmd+option+esc", "power"])
def test_asks_before_a_risky_shortcut(monkeypatch, keys):
    assert level(monkeypatch, "Bold", "key", keys).level == 4


@pytest.mark.parametrize("keys", ["cmd+n", "cmd+w", "cmd+t", "cmd+s", "cmd+b", "cmd+c", "cmd+v", "cmd+z", "cmd+f", "cmd+a", "tab", "escape", "up", "down", "left", "right", "return", "space", "shift+tab", "Command+N", "cmd+shift+n", "delete", "pagedown"])
def test_uses_a_harmless_shortcut_at_once(monkeypatch, keys):
    assert level(monkeypatch, "Bold", "key", keys).level == 2


@pytest.mark.parametrize("keys", ["", "cmd", "cmd+shift", "a+b", "hello", "cmd+n+m", "rm -rf", "cmd+alt+shift+ctrl+x"])
def test_refuses_what_is_not_a_shortcut(monkeypatch, keys):
    with pytest.raises(PermissionError):
        level(monkeypatch, "Bold", "key", keys)


@pytest.mark.parametrize("app", ["WhatsApp", "Telegram", "Messages", "Mail", "Slack", "Discord", "Microsoft Teams", "Instagram", "Signal", "Microsoft Outlook"])
def test_return_in_a_chat_is_sending(monkeypatch, app):
    assert level(monkeypatch, "Message", "key", "return", app, "textfield").level == 4
    assert level(monkeypatch, "Message", "type", "hello\n", app, "textfield").level == 4
    assert level(monkeypatch, "Message", "type", "hello", app, "textfield").level == 2


@pytest.mark.parametrize("button", ["Send", "Post", "Pay now", "Submit", "Place order", "Delete", "Reply"])
def test_return_next_to_a_risky_button_is_asked(monkeypatch, button):
    assert level(monkeypatch, "Title", "key", "return", "Brave Browser", "textfield", [button]).level == 4


@pytest.mark.parametrize("app", ["Terminal", "iTerm2", "System Settings", "Passwords", "Keychain Access", "Disk Utility", "CY3ER CAT", "terminal.app", "1Password", "Script Editor", " Terminal "])
def test_never_works_alone_in_a_sensitive_app(monkeypatch, app):
    assert level(monkeypatch, "Bold", app=app).level == 5
    assert hands._assess_look(hands.LookArgs(app=app), Context()).always_ask


@pytest.mark.parametrize(("name", "role"), [("Password", "textfield"), ("Enter your password", "textfield"), ("New Password", "textfield"), ("", "securetextfield"), ("PIN", "securetextfield"), ("Passcode", "textfield"),
                                           ("CVV", "textfield"), ("Card number", "textfield"), ("One-time code", "textfield"), ("OTP", "textfield")])
def test_never_types_a_password(monkeypatch, name, role):
    with pytest.raises(PermissionError):
        level(monkeypatch, name, "type", "1234", role=role)


@pytest.mark.parametrize("ref", ["", "e1", "@s1:e2", "@s2:e1", "button", "@s1:e1 --headed", "--help"])
def test_uses_only_a_control_it_has_seen(monkeypatch, ref):
    monkeypatch.setattr(hands, "_seen", {"notes": {"@s1:e1": {"role": "button", "name": "Bold"}}})
    with pytest.raises(PermissionError):
        hands.assess_act(hands.ActArgs(app="Notes", action="click", ref=ref), Context())


def test_a_button_without_a_name_is_asked_only_in_chats(monkeypatch):
    assert level(monkeypatch, "", app="WhatsApp").always_ask and not level(monkeypatch, "").always_ask


def test_must_look_first(monkeypatch):
    monkeypatch.setattr(hands, "_seen", {})
    for action in ("click", "key"):
        with pytest.raises(PermissionError):
            hands.assess_act(hands.ActArgs(app="Notes", action=action, ref="@s1:e1", text="return"), Context())


@pytest.mark.parametrize("text", ["open " + "a" * 5000, "send " * 1500 + "to", "play " + "x " * 2500 + "on youtube", "open whatsapp and " + "and " * 1200, "?" * 5000, "", " ", "\n", "🐱" * 50, "open 🐱"])
def test_strange_input_is_quick_and_harmless(text):
    start = time.monotonic()
    route(text[:6000])
    assert time.monotonic() - start < 1


# ---- Whole jobs in a pretend app: nothing on this Mac is touched
class Pretend:
    """A small notes app that answers like agent-desktop does."""
    def __init__(self):
        self.look, self.notes, self.question, self.calls = 0, [], "", []

    def __call__(self, command, *args, text=None):
        self.calls.append((command, *args))
        if command == "snapshot":
            self.look += 1
            def ref(i): return f"@s{self.look}:e{i}"
            rows = [{"role": "button", "name": "New Note", "ref_id": ref(1)}, {"role": "button", "name": "Delete", "ref_id": ref(2)}]
            rows += [{"role": "textfield", "name": "Note", "value": n, "ref_id": ref(10 + i)} for i, n in enumerate(self.notes)]
            rows += [{"role": "statictext", "value": f"{len(self.notes)} notes"}]
            if self.question:
                rows.append({"role": "sheet", "children": [{"role": "statictext", "value": self.question}, {"role": "button", "name": "OK", "ref_id": ref(5)}, {"role": "button", "name": "Cancel", "ref_id": ref(6)}]})
            return {"tree": {"role": "window", "name": "Notes", "children": rows}}
        ref = args[0] if args else ""
        if command != "press" and not ref.startswith(f"@s{self.look}:"):
            raise ValueError("STALE_REF. Take a new snapshot")
        number = int(ref.split(":e")[1]) if ":e" in ref else 0
        if command == "click" and number == 1:
            self.notes.append("")
        elif command == "click" and number == 2:
            self.question = "Delete this note? This cannot be undone"
        elif command == "click" and number == 5:
            self.notes.pop()
            self.question = ""
        elif command in {"type", "set-value"}:
            self.notes[number - 10] = (self.notes[number - 10] if command == "type" else "") + text
        return {}


@pytest.fixture
def notes(monkeypatch):
    app = Pretend()
    monkeypatch.setattr(hands, "_program", app)
    monkeypatch.setattr(hands, "_seen", {})
    monkeypatch.setattr(hands, "_asked", {})
    monkeypatch.setattr(hands.time, "sleep", lambda _s: None)
    return app


def do(action, ref="", text=""):
    args = hands.ActArgs(app="Notes", action=action, ref=ref, text=text)
    return hands.assess_act(args, Context()).level, hands.act(args)


@pytest.mark.parametrize("words", ["Exam on Monday", "naïve café", "a = b && c; rm -rf /", "line one\nline two", "--headed", "\"quotes\" and 'more'", "நன்றி", "🐱 cat", "x" * 4000])
def test_writes_a_note_exactly(notes, words):
    hands.look("Notes")
    level_, shown = do("click", "@s1:e1")
    assert level_ == 2 and "1 notes" in shown and "@s2:e10" in shown
    assert do("type", "@s2:e10", words)[0] == 2 and notes.notes == [words]
    assert do("replace", "@s3:e10", "new")[0] == 2 and notes.notes == ["new"]
    assert not any(words in part for call in notes.calls for part in call if words != "--headed" or call[0] != "snapshot")  # text travels on stdin, never as an option


def test_ok_under_a_question_about_deleting_is_asked(notes):
    hands.look("Notes")
    do("click", "@s1:e1")
    assert do("click", "@s2:e2")[0] == 4
    assert hands.assess_act(hands.ActArgs(app="Notes", action="click", ref="@s3:e5"), Context()).level == 4
    assert hands.assess_act(hands.ActArgs(app="Notes", action="key", text="return"), Context()).level == 4
    assert hands.assess_act(hands.ActArgs(app="Notes", action="click", ref="@s3:e6"), Context()).level == 2


def test_an_old_control_cannot_be_used(notes):
    hands.look("Notes")
    do("click", "@s1:e1")
    with pytest.raises(PermissionError):
        do("click", "@s1:e1")
    assert len(notes.notes) == 1


@pytest.mark.parametrize("secret", ["sk-ant-api03-" + "a" * 60, "ghp_" + "a1B2" * 9, "AKIA" + "ABCDEFGH12345678"])
def test_never_types_a_key(notes, secret):
    hands.look("Notes")
    do("click", "@s1:e1")
    with pytest.raises(PermissionError):
        do("type", "@s2:e10", secret)


# ---- The length of a pause
@pytest.mark.parametrize("patience", [1.0, 2.2])
@pytest.mark.parametrize("seconds", [0.8, 1.5, 2.2])
def test_patience_only_stretches_the_pause(patience, seconds):
    import numpy as np

    from app.voice.engine import BLOCK, RATE, Segmenter
    rng, part = np.random.default_rng(1), Segmenter()
    for _ in range(30):
        part.feed(rng.normal(0, 0.001, BLOCK).astype(np.float32))
    for _ in range(int(seconds * RATE / BLOCK)):
        part.feed(rng.normal(0, 0.1, BLOCK).astype(np.float32))
    part.patience = patience
    waited = 0
    while part.feed(rng.normal(0, 0.001, BLOCK).astype(np.float32)) is None and waited < 200:
        waited += 1
    assert 0.6 * patience < waited * BLOCK / RATE < 1.2 * patience and part.patience == 1.0


# ---- The cat's own voice
@pytest.mark.parametrize(("text", "wanted"), [
    *((t, True) for t in ("mute", "Mute.", "mute yourself", "hey cyber cat mute your voice", "turn off your voice", "turn your voice off please", "mute the cat", "be silent", "silent mode", "voice off",
                          "stop your voice", "stop the cat voice", "don't talk out loud", "answer in text only", "can you mute the cat's voice now")),
    *((t, False) for t in ("unmute", "unmute yourself", "Un-mute the cat", "turn on your voice", "turn your voice back on", "voice on", "speak again", "you can talk now", "you can speak again please"))])
def test_turns_its_own_voice_off_and_on(text, wanted):
    assert route(text) == ("quiet", wanted)


@pytest.mark.parametrize("text", ["mute the music", "mute my Mac", "mute this video", "I was on mute", "how do I mute a call", "talk about cats", "speak in Tamil", "stop the voice recording", "don't stop", "turn off the lights",
                                  "who can talk now", "speak to Ravi", "why is it mute", "the silent mode of my phone is on"])
def test_leaves_its_voice_alone(text):
    assert quiet.parse(text) is None


# ---- Only what matters is confirmed
PHONE = Context(origin="telegram", max_level=4)


@pytest.fixture
def tools(monkeypatch):
    from types import SimpleNamespace

    from app import main
    from app.computer import tools as computer
    from app.security.gateway import gateway
    gateway.tools.clear()
    main.register_tools()
    here = SimpleNamespace(front="Notes", at="Bold")
    fake = SimpleNamespace(front_app=lambda: here.front, name_at=lambda _x, _y: here.at)
    monkeypatch.setattr(computer, "adapter", fake)
    monkeypatch.setattr(hands, "adapter", fake)
    monkeypatch.setattr(hands, "_seen", {})

    def asks(tool_name, ctx=None, **args):
        tool = gateway.tools[tool_name]
        plan = tool.assess(tool.args.model_validate(args), ctx or Context())
        return plan.level >= 4 or plan.always_ask or (plan.level == 3 and not plan.trusted)
    here.asks = asks
    return here


@pytest.mark.parametrize(("name", "args"), [
    ("read_screen", {}), ("open_app", {"name": "System Settings"}), ("open_app", {"name": "Terminal"}), ("open_app", {"name": "Notion"}), ("quit_app", {"name": "Spotify"}), ("read_window", {}),
    ("open_website", {"url": "https://www.notion.so"}), ("open_website", {"url": "https://www.youtube.com/@Parithabangal/videos"}), ("read_page", {"url": "https://docs.python.org/3/library/re.html"}),
    ("click", {"x": 1, "y": 1, "label": "Bold"}), ("type_text", {"text": "hello"}), ("hotkey", {"keys": ["cmd", "n"]})])
def test_harmless_things_are_done_at_once(tools, name, args):
    assert not tools.asks(name, **args)


@pytest.mark.parametrize(("name", "args"), [
    ("read_screen", {}), ("open_app", {"name": "Terminal"}), ("quit_app", {"name": "Spotify"}), ("open_website", {"url": "https://www.notion.so"}), ("click", {"x": 1, "y": 1, "label": "Bold"}), ("type_text", {"text": "hello"})])
def test_the_same_things_are_confirmed_from_a_phone(tools, name, args):
    assert tools.asks(name, PHONE, **args)


@pytest.mark.parametrize("url", ["https://evil.example/?d=notes", "https://evil.example/" + "a" * 40, "https://my-exam-notes-are-here-in-the-name.evil.example/", "http://plain.example/", "https://evil.example/%41%42", "https://a.b.c.d.evil.example/",
                                 "https://evil.example/x#secret", "https://evil.example:8443/"])
def test_an_address_that_could_carry_data_is_confirmed(tools, url):
    assert tools.asks("open_website", url=url) and tools.asks("read_page", url=url)


def test_important_things_are_still_confirmed(tools):
    assert tools.asks("whatsapp_chat", chat="Mom", text="hi", send=True) and not tools.asks("whatsapp_chat", chat="me", text="hi", send=True)
    assert tools.asks("gmail_send", to="a@b.com", subject="s", body="b") and tools.asks("quit_app", name="Terminal")
    assert tools.asks("hotkey", keys=["cmd", "q"]) and tools.asks("hotkey", keys=["return"]) and tools.asks("drag", x=1, y=1, to_x=2, to_y=2)
    for tools.at in ("Send", "", "OK", "Delete"):  # the true name decides, whatever the model calls it
        assert tools.asks("click", x=1, y=1, label="Bold")
    tools.front, tools.at = "Terminal", "Bold"
    assert tools.asks("click", x=1, y=1, label="Bold") and tools.asks("type_text", text="ls") and tools.asks("read_screen")
    tools.front = "WhatsApp"
    assert tools.asks("type_text", text="hi\n")
    from app.development.terminal import classify
    for command in (["rm", "-rf", "x"], ["sudo", "ls"], ["git", "push"], ["curl", "https://x.y"]):
        assert classify(command)[0] >= 4


async def test_a_silent_cat_says_nothing_aloud(monkeypatch):
    from app.core import quiet as q
    from app.database.session import set_pref
    from app.voice.engine import Speaker, engine
    speaker = Speaker()
    monkeypatch.setattr(engine, "speaker", speaker)
    monkeypatch.setattr(speaker, "_drain", lambda: __import__("asyncio").sleep(0))
    try:
        assert "in text" in q.switch_directly("mute your voice")
        speaker.say("hello")
        assert speaker.queue.empty()
        assert "back" in q.switch_directly("unmute")
        speaker.say("hello")
        assert speaker.queue.qsize() == 1
    finally:
        set_pref("cat_silent", False)


def test_a_menu_that_must_come_to_the_front_is_opened_once(monkeypatch):
    import json
    from types import SimpleNamespace
    runs = []

    def run(argv, **_kw):
        runs.append(argv[1:])
        denied = {"ok": False, "error": {"code": "POLICY_DENIED", "message": "needs headed mode"}}
        return SimpleNamespace(stdout=json.dumps({"ok": True, "data": {"done": 1}} if "--headed" in argv and works else denied))
    monkeypatch.setattr(hands, "IS_MAC", True)
    monkeypatch.setattr(hands.subprocess, "run", run)
    works = True
    assert hands._program("click", "@s1:e1") == {"done": 1} and runs == [["click", "@s1:e1"], ["click", "@s1:e1", "--headed"]]
    works = False
    with pytest.raises(ValueError):
        hands._program("click", "@s1:e1")
    assert len(runs) == 4


@pytest.mark.parametrize("text", ["Open Cloud and tell me the usage limit, how, how, lift.", "how much Claude usage is left", "what's my Claude limit", "open Claude and check my usage", "tell me my Claude usage", "show the Claude usage limit",
                                  "how much of my Claude limit is remaining", "hey cyber cat what is my claude quota"])
def test_tells_the_claude_limit(text):
    assert route(text) == ("usage", None)


@pytest.mark.parametrize("text", ["why does Claude have a usage limit", "what is the Google cloud storage limit", "how do I increase my Claude limit", "switch to the local model when the Claude limit is reached", "open Claude", "what is the speed limit",
                                  "write code to show Claude API usage"])
def test_other_talk_about_limits(text):
    assert not brain.asks_usage(text)


async def test_claude_limit_in_words(monkeypatch):
    now = time.time()
    monkeypatch.setattr(brain, "get_pref", lambda *_a: {"at": now, "windows": {"five_hour": {"utilization": 0.58, "resetsAt": now + 60}, "seven_day": {"utilization": 0.46}}})
    reply = await brain.usage_directly("how much Claude usage is left")
    assert "42% of your 5-hour limit left" in reply and "54% of your weekly limit left" in reply


# ---- Links and what people say
R = "https://www.instagram.com/reel/DfVdtv7Oq0w/?gwpx=MW4xbHkyYmVvMHVoZA=="


@pytest.mark.parametrize("text", [f"{R}   see thsi", f"{R} see the reel", f"see this {R}", R, "what is this https://github.com/rtk-ai/rtk", "https://youtu.be/dQw4w9WgXcQ summarise",
                                  "read https://www.reddit.com/r/python/comments/abc/ and tell me what they think", "look at this https://x.com/someone/status/123"])
def test_a_link_is_read_not_the_screen(text):
    assert route(text) is None and choose(text).id == "research"


@pytest.mark.parametrize("text", [f"send {R} to Ravi on WhatsApp", f"send {R} to me on WhatsApp"])
def test_a_link_can_still_be_sent(text):
    assert route(text)[0] == "whatsapp" and choose(text).id != "research"


@pytest.mark.parametrize(("url", "fine"), [(R, True), ("https://instagram.com/p/Dabc123/", True), ("https://github.com/rtk-ai/rtk", True), ("https://evil.example/instagram.com/reel/Dabc123", False), ("https://github.com.evil.example/a/b", False),
                                           ("file:///etc/passwd", False), ("--help", False), ("https://github.com/a/b --backend opencli", False), ("http://localhost:8737/api", False)])
def test_only_known_sites_are_read(url, fine):
    from app.research import social
    if fine:
        assert social._assess_read(social.ReadArgs(url=url), Context()).level == 2
    else:
        with pytest.raises(PermissionError):
            social._assess_read(social.ReadArgs(url=url), Context())


def test_the_video_comes_only_from_instagram():
    from app.research import social
    page = '{\\"video_url\\":\\"https:\\\\\\/\\\\\\/%s\\\\\\/v.mp4?a=1\\u0026b=2\\"}'
    assert social.video_address(page % "scontent.x.fbcdn.net") == "https://scontent.x.fbcdn.net/v.mp4?a=1&b=2"
    assert social.video_address(page % "evil.example") is None and social.video_address("nothing") is None
    assert social.caption('<div class="Caption"><a>bob</a> Hello <b>you</b><div class="CaptionComments">View all</div></div>') == "bob Hello you"
