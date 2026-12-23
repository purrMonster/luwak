"""House control against a stand-in that answers in the shape Home Assistant 2026.12.2 does."""
import json

import httpx
import pytest

from luwak.brain import Brain
from luwak.house import HomeAssistant, House, HouseError
from conftest import fake_embed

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
