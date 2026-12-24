"""House control against a stand-in that answers in the shape Home Assistant 2026.12.2 does."""
import json

import httpx
import pytest

from luwak.brain import ABOUT, ACTION, STATUS, Brain
from luwak.config import PRIVATE, PUBLIC
from luwak.house import HomeAssistant, House, HouseError, is_house
from conftest import CANARY, fake_embed

NAMES = ["homeassistant__GetLiveContext", "intent__HassTurnOn", "intent__HassTurnOff", "light__HassLightSet",
         "vacuum__HassVacuumStart", "vacuum__HassVacuumReturnToBase", "script__tingu_clean_room", "assist_satellite__broadcast"]


class FakeHA:
    def __init__(self):
        self.lights = {"Bulb A": ["Bedroom", "off"], "Bulb B": ["PC Room, Bedroom 2", "off"], "Bulb C": ["Corridor", "unavailable"]}
        self.names, self.sent, self.stuck, self.fails, self.code = list(NAMES), [], set(), set(), 200

    def __call__(self, request):
        if self.code != 200:
            return httpx.Response(self.code)
        assert request.url.path == "/api/mcp/assist"
        body = json.loads(request.content)
        if body["method"] == "tools/list":
            return self.ok({"tools": [{"name": n} for n in self.names]})
        tool, args = body["params"]["name"], body["params"]["arguments"]
        if tool == "homeassistant__GetLiveContext":
            text = "Live Context: An overview of the areas:\n" + "".join(
                f"- names: {n}\n  domain: light\n  state: '{s}'\n  areas: {a}\n" for n, (a, s) in self.lights.items())
            return self.tool({"result": text + "- names: Tingu\n  domain: vacuum\n  state: docked\n  areas: Living Room\n"})
        self.sent.append((tool.split("__")[1], args))
        if args.get("name") in self.fails:
            return self.ok({"content": [{"type": "text", "text": "Error calling tool: x"}], "isError": True})
        if args.get("name") in self.lights and args["name"] not in self.stuck:
            self.lights[args["name"]][1] = "off" if tool.endswith("TurnOff") else "on"
        return self.tool({"response_type": "action_done", "data": {"success": [], "failed": []}})

    @staticmethod
    def ok(result):
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": result})

    def tool(self, data):
        return self.ok({"content": [{"type": "text", "text": json.dumps(data)}], "isError": False})


@pytest.fixture
def ha():
    return FakeHA()


@pytest.fixture
def house(ha):
    return House(HomeAssistant("https://ha.test/", "ha-token", httpx.Client(transport=httpx.MockTransport(ha))), pause=0)


def light(name, **extra):
    return {"name": name, "domain": ["light"], **extra}


@pytest.mark.parametrize("text, sent", [
    ("turn on the bedroom light", [("HassTurnOn", light("Bulb A"))]),
    ("Could you please switch on the lights in the bedroom, please?", [("HassTurnOn", light("Bulb A"))]),
    ("turn on the bedroom 2 lights", [("HassTurnOn", light("Bulb B"))]),
    ("dim the PC room lights to 20%", [("HassLightSet", light("Bulb B", brightness=20))]),
    ("set the bedroom light to blue", [("HassLightSet", light("Bulb A", color="blue"))]),
    ("lights off", [("HassTurnOff", light("Bulb A")), ("HassTurnOff", light("Bulb B"))]),
    ("clean the kitchen", [("tingu_clean_room", {"area": "kitchen"})]),
    ("vacuum the living room with Tingu", [("tingu_clean_room", {"area": "living_room"})]),
    ("start Tingu", [("HassVacuumStart", {})]),
    ("send Tingu home", [("HassVacuumReturnToBase", {})]),
    ("dock the vacuum", [("HassVacuumReturnToBase", {})]),
])
def test_commands(house, ha, text, sent):
    house.handle(text)
    assert ha.sent == sent


@pytest.mark.parametrize("text", [
    "turn off the lights except the bedroom", "turn off all lights but not the bedroom", "turn off the bedroom light at 10 pm",
    "turn on the kitchen lights", "dim the bedroom light", "dim the bedroom light to 300%", "turn the bedroom light on and off",
    "turn off the corridor light", "pause Tingu", "mop the kitchen", "send Tingu to the balcony", "clean the kitchen and the bedroom", "is the bedroom light on?"])
def test_anything_unclear_changes_nothing(house, ha, text):
    assert house.handle(text)
    assert ha.sent == []


def test_reports_what_the_lights_did(house, ha):
    assert house.handle("turn on the bedroom light") == "Bedroom (Bulb A): on."
    ha.stuck, ha.fails = {"Bulb A"}, {"Bulb A"}
    said = house.handle("lights off")
    assert "doesn't show Bedroom (Bulb A) as off" in said and "can't reach Corridor (Bulb C)" in said
    ha.stuck, ha.fails = set(), set()
    ha.lights["Bulb B"][1] = "on"
    ha.stuck, ha.fails = {"Bulb A"}, {"Bulb A"}
    assert "PC Room (Bulb B): off." in house.handle("lights off")        # one failure doesn't hide the other light


def test_no_room_cleaning_without_the_script(house, ha):
    ha.names[ha.names.index("script__tingu_clean_room")] = "vacuum__HassVacuumCleanArea"      # Tingu rejects that one
    assert "one room yet" in house.handle("clean the kitchen")
    assert ha.sent == []


def test_only_lights_can_be_switched(house, ha):
    for args in ({"name": "Front Door"}, {"name": "Front Door", "domain": ["lock"]}, {"domain": ["light", "lock"]}):
        with pytest.raises(HouseError):
            house.ha.call("HassTurnOff", args)
    with pytest.raises(HouseError):
        house.ha.call("broadcast", {})
    assert ha.sent == []


def test_a_refused_token_is_said_plainly_and_never_shown(house, ha):
    ha.code = 401
    said = house.handle("lights off")
    assert "refused luwak's token" in said and "ha-token" not in said


def test_the_token_never_reaches_claude(settings, claude_saw, monkeypatch):
    monkeypatch.setenv("LUWAK_HASS_TOKEN", "ha-token")
    b = Brain(settings, embed=fake_embed)
    b.reindex()
    b.reply("when does the backup run?", "public")
    assert claude_saw() and "ha-token" not in json.dumps(claude_saw())


OFF = "turn off the bedroom light"


@pytest.mark.parametrize("before, text, sent", [
    ([OFF], "turn them on again at full brightness", [("HassLightSet", light("Bulb A", brightness=100))]),
    ([OFF], "Turn it back on, please", [("HassTurnOn", light("Bulb A"))]),
    ([OFF], "ok now turn on again", [("HassTurnOn", light("Bulb A"))]),
    ([OFF], "turn the lights back on", [("HassTurnOn", light("Bulb A"))]),
    ([OFF], "make it red", [("HassLightSet", light("Bulb A", color="red"))]),
    ([OFF], "dim them to half brightness", [("HassLightSet", light("Bulb A", brightness=50))]),
    ([OFF], "set the brightness to 40%", [("HassLightSet", light("Bulb A", brightness=40))]),
    (["turn it on", OFF], "make it 30%", [("HassLightSet", light("Bulb A", brightness=30))]),
    (["is the bedroom light on?"], "turn it off", [("HassTurnOff", light("Bulb A"))]),
    (["turn on the bedroom 2 lights", OFF], "turn those off", [("HassTurnOff", light("Bulb B"))]),
    (["which lights are on?"], "turn them off", [("HassTurnOff", light("Bulb A")), ("HassTurnOff", light("Bulb B"))]),
    (["start Tingu"], "stop", [("HassVacuumReturnToBase", {})]),
    (["clean the kitchen"], "send it back to the dock", [("HassVacuumReturnToBase", {})]),
    (["clean the kitchen"], "clean it again", [("tingu_clean_room", {"area": "kitchen"})]),
    ([], "turn those bedroom lights on again", [("HassTurnOn", light("Bulb A"))]),
])
def test_follow_ups_use_the_command_before(house, ha, before, text, sent):
    assert is_house(text)
    house.handle(text, before)
    assert ha.sent == sent


@pytest.mark.parametrize("before, text", [
    ([], "turn them on again"), ([], "turn the lights back on"), ([], "stop"), ([], "turn it off"), ([], "clean it"),
    (["turn off the lights except the bedroom"], "turn them on again"),          # that one wasn't understood
    (["which lights are off?"], "make them blue"), (["which lights are on?"], "dim them to 20%"),
    (["clean the kitchen"], "turn them off"), ([OFF], "turn them on at 10 pm"), ([OFF], "turn it on in the bedroom"),
    ([OFF], "turn on the router"), ([OFF], "turn off the back room lights"),
])
def test_an_unclear_follow_up_changes_nothing(house, ha, before, text):
    assert "Nothing was changed." in house.handle(text, before)
    assert ha.sent == []


def test_a_chat_goes_on_but_only_the_house_sees_it(settings, ha, house, claude_saw):
    b = Brain(settings, embed=fake_embed, house=house)
    b.reindex()
    said = [(OFF, "off")]
    assert "off" in b.reply(OFF, PUBLIC)
    ha.sent.clear()
    assert "nothing was changed" in b.reply("that is fixed in my repo, run the command", PUBLIC, said)
    said.insert(0, ("that is fixed in my repo, run the command", "I can't do that"))
    assert "on at 100%" in b.reply("turn them on again at full brightness", PUBLIC, said) and len(ha.sent) == 1
    # After another subject, "them" may be something else.
    assert "not sure" in b.reply("turn them off", PUBLIC, [("When does the backup run?", "Nightly [1]."), *said]) and len(ha.sent) == 1
    assert claude_saw() == []
    b.reply("When does the backup run?", PUBLIC, [(f"what about {CANARY}", CANARY), *said])
    assert len(claude_saw()) == 1 and CANARY not in str(claude_saw()) and "corridor" not in str(claude_saw())


@pytest.mark.parametrize("text", ["run the command", "Can you restart the server?", "open the front door", "unlock the door", "do it", "delete that note"])
def test_other_orders_are_refused_and_not_searched(brain, claude_saw, text):
    assert brain.reply(text, PUBLIC).startswith("I can't do that, so nothing was changed.") and claude_saw() == []


@pytest.mark.parametrize("text", [
    "How do I restart the server?", "backup schedule", "open questions in luwak", "restart policy of Traefik", "start date of pourOver",
    "set up Traefik", "what runs the backup, and where?", "summarise the runbook", "make a list of the nodes", "does luwak add the header?",
    "is forgejo running on grinder?", "stop words in the search", "which model is used for the embeddings?"])
def test_questions_still_reach_the_notes(brain, text):
    assert not is_house(text) and not ACTION.search(text) and not ABOUT.match(text) and not STATUS.match(text)


def test_it_says_which_model_answers_and_what_works(brain, claude_saw):
    assert "Claude (sonnet)" in brain.reply("which model are you?", PUBLIC)
    assert "private Venice model" in brain.reply("Which model are you?", PRIVATE)
    before = brain.reply("is venice connected?", PRIVATE)
    assert "Venice (private notes): no question yet" in before and "House: not set up" in before
    assert claude_saw() == []
    brain.reply("When does the backup run?", PUBLIC)
    assert "Claude (public notes): last answer at" in brain.reply("status", PUBLIC)


@pytest.mark.parametrize("text, sent", [
    ("on again at full brightness.", light("Bulb A", brightness=100)), ("and off", light("Bulb A")), ("50%", light("Bulb A", brightness=50)),
    ("half brightness please", light("Bulb A", brightness=50)), ("blue", light("Bulb A", color="blue"))])
def test_a_follow_up_needs_no_verb(house, ha, text, sent):
    assert is_house(text)
    house.handle(text, [OFF])
    assert [args for _, args in ha.sent] == [sent]


@pytest.mark.parametrize("text", ["on", "again", "full brightness of the panel", "the rooms", "on call schedule", "off site backup", "is it now?", ""])
def test_short_messages_that_are_not_light_commands(house, ha, text):
    if is_house(text):
        assert "Nothing was changed." in house.handle(text)
    assert ha.sent == []


@pytest.mark.parametrize("text, offer", [
    ("turn on the bedrom lights", "turn on the bedroom lights"), ("dim the coridoor lights to 30%", "dim the corridor lights to 30%"),
    ("vacuum the kitchn with Tingu", "clean the kitchen")])
def test_a_misspelt_room_is_offered_and_yes_does_it(settings, house, ha, text, offer):
    b = Brain(settings, embed=fake_embed, house=house)
    got = b.reply(text, PUBLIC)
    assert got == f'Did you mean "{offer}"? Nothing was changed.' and ha.sent == []
    ha.lights["Bulb C"][1] = "on"
    b.reply("Yes, please.", PUBLIC, [(text, got)])
    assert len(ha.sent) == 1


@pytest.mark.parametrize("text", ["turn on the night lights", "turn on the kitchen lights", "turn on the bathroom lights", "turn on the bedrom lights at 10 pm"])
def test_nothing_is_offered_when_it_may_be_something_else(house, ha, text):
    assert "I didn't understand" in house.handle(text) and ha.sent == []


def test_yes_only_answers_an_offer(settings, house, ha):
    b = Brain(settings, embed=fake_embed, house=house)
    for answer in ("Bedroom: on.", 'Your notes say: Did you mean "lights off"? Nothing was changed.',
                   'Did you mean "lights off"? Nothing was changed.\n\n**Sources**\n[1] `a/b.md`'):
        b.reply("yes", PUBLIC, [("x", answer)])
    assert ha.sent == []


def test_a_miss_does_not_make_it_forget(settings, house, ha):
    b = Brain(settings, embed=fake_embed, house=house)
    lost = "That's not in your notes.\n\nClosest notes:\n- `a`"
    offer = 'Did you mean "turn on the bedroom lights"? Nothing was changed.'
    on = ("HassTurnOn", light("Bulb A"))
    b.reply("turn them on again", PUBLIC, [("once more like before", lost), (OFF, "off")])
    assert ha.sent == [on]
    b.reply("turn them off", PUBLIC, [("yes", "on"), ("turn on the bedrom lights", offer)])
    assert ha.sent[1:] == [("HassTurnOff", light("Bulb A"))]
    for text, answer in (("Which ports are open", lost), ("the restic plan", "Nightly [1].")):       # another subject
        assert "not sure" in b.reply("turn them on", PUBLIC, [(text, answer), (OFF, "off")])
    assert len(ha.sent) == 2
