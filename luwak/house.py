"""Recognises house commands and carries them out through Home Assistant's MCP server. No model is involved.

A house command needs both an action and a thing in the house: "clean the kitchen" is a command,
"clean up the runbook" and "why did Tingu stop docking?" are questions.

When any part of a command isn't understood, nothing is changed. "Turn off the lights except the
bedroom" must not turn off every light.

"Turn them on again" gets its lights from the house command just before it in the same chat. If there is
none, or it wasn't understood either, nothing is changed.
"""
from __future__ import annotations

import json
import re
import time
from difflib import get_close_matches

import httpx
import yaml

WAKE = re.compile(r"^\s*(?:(?:hey|ok|okay)[\s,]+)?luwak\b[\s,:!.]*", re.I)
_THING = (r"(?:lights?|lamps?|bulbs?|tingu|vacuum|hoover|corridor|pc room|bedroom|living room|foyer|entrance|"
          r"kitchen|dining room|balcony)")
_POLITE = r"^(?:(?:ok|okay|and|then|now|also)\s+)*(?:please\s+|(?:can|could|would) you\s+(?:please\s+)?)?(?:now\s+)?"
_IT = r"(?:it|them|they|those|these|that|this)"
ORDER = re.compile(_POLITE + r"(?:turn|switch|dim|brighten|set(?!\s+up)|clean|vacuum|mop|dock|send|start|stop|pause|return)\b"
                   r".*\b" + _THING + r"\b", re.I)
SHORT = re.compile(r"^" + r"(?:(?:the|all)\s+)*(?:[\w ]+\s)?lights?\s+(?:on|off)\W*$", re.I)
ASK = re.compile(r"^(?:is|are)\b.*\b" + _THING + r"\b.*\b(?:on|off|docked|cleaning|running)\W*$|"
                 r"^(?:which|what) lights are\b", re.I)
COLORS = {"red", "orange", "yellow", "green", "blue", "purple", "pink", "white"}
# Commands that name nothing in the house, so they lean on the one before.
FOLLOW = re.compile(_POLITE + r"(?:(?:turn|switch)\s+(?:" + _IT + r"\s+)?(?:back\s+)?(?:on|off)\b|"
                    r"(?:turn|switch|set|make)\s+" + _IT + r"\s.*(?:\b(?:on|off|percent|brightness|" + "|".join(sorted(COLORS)) + r")\b|%)|"
                    r"(?:dim|brighten|start|stop|pause|dock|return|send|clean|vacuum)\s+" + _IT + r"\b|"
                    r"set\s+(?:the\s+)?brightness\b|stop\W*$)|"
                    r"^(?:is|are)\s+(?:it|they)\s+(?:still\s+)?(?:on|off|docked|cleaning)(?:\s+now)?\W*$", re.I)

ROBOT = re.compile(r"\b(?:tingu|(?:the )?(?:vacuum|hoover)(?: cleaner)?)\b")
CLEAN = re.compile(r"^(?:clean|vacuum|hoover)\b(?: up)?")
WHOLE = {"", "house", "home", "flat", "whole house", "whole flat", "everywhere", "everything"}
# What script.tingu_clean_room calls each room. Tingu rejects Home Assistant's own room-clean command.
ROOMS = {"corridor": "corridor", "pc room": "pc_room", "bedroom 2": "pc_room", "bedroom": "bedroom",
         "living room": "living_room", "foyer": "foyer", "entrance": "foyer", "kitchen": "kitchen",
         "dining room": "dining_room", "balcony": "balcony"}
# Words that carry no meaning of their own in a light command. Anything else left over stops it.
FILLER = {"turn", "make", "still", "switch", "set", "dim", "brighten", "the", "all", "my", "in", "of", "and", "to", "at", "light", "lights",
          "lamp", "lamps", "bulb", "bulbs", "is", "are", "which", "what", "please", "now", "every", "both", "room", "rooms"}
KNOWN = FILLER | COLORS | {"on", "off"}
NOTHING = "Nothing was changed."


def strip_wake(text: str) -> str:
    return WAKE.sub("", text, count=1).strip()


def is_house(text: str) -> bool:
    return bool(ORDER.match(text) or SHORT.match(text) or ASK.match(text) or FOLLOW.match(text)
                or _only_the_change(text))


def _plain(text: str) -> str:
    low = re.sub(r"[?!.,]+(?=\s|$)", "", text.lower()).strip()
    low = re.sub(_POLITE, "", low).removesuffix(" please").strip()
    low = re.sub(r"\s+(?:again|now)$", " again", low)
    return re.sub(r"\bback (on|off)\b", r"\1 again", low)


def _only_the_change(text: str) -> bool:
    """"On again at full brightness", "off", "50%": every word belongs to a light command, and one says what to change."""
    words = _amount(_plain(text))[0].split()
    return (all(w in KNOWN or w == "again" or re.fullmatch(_IT + r"|\d{1,3}%", w) for w in words)
            and any(w in COLORS or w in ("on", "off") or w.endswith("%") for w in words))


def _amount(text: str) -> tuple[str, str | None]:
    """The text with its brightness written as "40%", and that number."""
    text = re.sub(r"\b(full|max|maximum|half) brightness\b", lambda m: "50%" if m[1] == "half" else "100%", text)
    level = re.search(r"\b(\d{1,3})\s*(?:%|percent\b)", text)
    if not level:
        return text, None
    return re.sub(r"\bbrightness\b", " ", text.replace(level[0], f" {level[1]}% ")), level[1]


def _near(word: str, choices: set[str]) -> str | None:
    """The one choice that `word` is a slip of the keyboard away from."""
    got = get_close_matches(word, sorted(choices), n=2, cutoff=0.83)
    return got[0] if len(got) == 1 else None


def _offer(command: str) -> str:
    return f'Did you mean "{command}"? {NOTHING}'


def offered(answer: str) -> str | None:
    """The command in an answer that is nothing but an offer. An answer from notes always has more to it, so it can't pose as one."""
    m = re.fullmatch(r'Did you mean "([^"\n]+)"\? ' + re.escape(NOTHING), answer.strip())
    return m[1] if m else None


def _names_something(low: str) -> bool:
    return bool(re.search(r"\b" + _THING + r"\b", low))


class HouseError(Exception):
    """Shown to the owner, so it never contains the token."""


class HomeAssistant:
    """The few tools luwak may use. Home Assistant decides which devices exist for this login."""
    PATH = "/api/mcp/assist"         # never /api/mcp, which can also serve admin tools
    LIGHTS = {"HassTurnOn", "HassTurnOff", "HassLightSet"}
    ALLOWED = LIGHTS | {"HassVacuumStart", "HassVacuumReturnToBase", "tingu_clean_room", "GetLiveContext"}

    def __init__(self, url: str, token: str, client: httpx.Client | None = None):
        self.url = url.rstrip("/") + self.PATH
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}
        self.client = client or httpx.Client(timeout=20)

    def _rpc(self, method: str, params: dict) -> dict:
        try:
            r = self.client.post(self.url, headers=self.headers,
                                 json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            if r.status_code in (401, 403):
                raise HouseError("Home Assistant refused luwak's token")
            r.raise_for_status()
            body = r.json()
        except httpx.ConnectError as exc:
            raise HouseError("Home Assistant can't be reached") from exc
        except httpx.TimeoutException as exc:
            raise HouseError("Home Assistant took too long to answer") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise HouseError("Home Assistant gave an answer I can't use") from exc
        if not isinstance(body, dict) or not isinstance(body.get("result"), dict):
            raise HouseError("Home Assistant couldn't do that")
        return body["result"]

    def tools(self) -> dict[str, str]:
        """Short name to full name. 2026.12 puts the owner in front, as in light__HassLightSet."""
        names = [t["name"] for t in self._rpc("tools/list", {}).get("tools", [])]
        return {n.rsplit("__", 1)[-1]: n for n in names if n.rsplit("__", 1)[-1] in self.ALLOWED}

    def call(self, tool: str, args: dict, tools: dict[str, str] | None = None) -> dict:
        if tool not in self.ALLOWED:
            raise HouseError("that tool isn't one luwak may use")
        # HassTurnOff also unlocks doors. luwak only ever sends it for lights.
        if tool in self.LIGHTS and args.get("domain") != ["light"]:
            raise HouseError("luwak only switches lights")
        full = (tools or self.tools()).get(tool)
        if not full:
            raise HouseError(f"Home Assistant doesn't offer {tool} to luwak")
        got = self._rpc("tools/call", {"name": full, "arguments": args})
        try:
            text = "".join(c.get("text", "") for c in got.get("content") or [])
            data = json.loads(text) if text.startswith("{") else {}
        except ValueError:
            data = {}
        if got.get("isError") or data.get("response_type") == "error" or "error" in data:
            raise HouseError("Home Assistant couldn't do that")
        if (data.get("data") or {}).get("failed"):
            raise HouseError("Home Assistant reported that part of it failed")
        return data

    def state(self, tools: dict[str, str]) -> list[dict]:
        """Lights, vacuums and the weather as Home Assistant sees them now."""
        text = str(self.call("GetLiveContext", {"domain": ["light", "vacuum", "weather"]}, tools).get("result") or "")
        try:
            items = yaml.safe_load(text[text.index("\n- "):])
            return [{"name": str(i["names"]), "domain": i["domain"], "state": str(i.get("state")),
                     "areas": [a.strip() for a in str(i.get("areas") or "").split(",") if a.strip()],
                     "percent": (i.get("attributes") or {}).get("brightness_pct"),
                     "temperature": (i.get("attributes") or {}).get("temperature")} for i in items]
        except (ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError) as exc:
            raise HouseError("Home Assistant gave a device list I can't read") from exc


class House:
    def __init__(self, ha: HomeAssistant, pause: float = 1.0):
        self.ha, self.pause = ha, pause

    def handle(self, text: str, before: list[str] = ()) -> str:
        """`before`: the house commands just before this one in the chat, newest first."""
        low, past = _plain(text), [_plain(t) for t in before]
        try:
            robot = self._about_robot(low, past)
            if robot is None:
                return self._unsure(low)
            tools = self.ha.tools()
            return self._robot(low, tools, past) if robot else self._lights(low, tools, past)
        except HouseError as exc:
            return f"That didn't work: {exc}."

    def _about_robot(self, low: str, past: list[str]) -> bool | None:
        """Tingu or the lights? None when neither this command nor one before it says so."""
        if ROBOT.search(low) and not re.search(r"\blights?\b", low) or re.match(r"(?:clean|mop|dock)\b", low):
            return True
        if _names_something(low):
            return False
        robot = self._about_robot(past[0], past[1:]) if past else None
        return None if robot and re.search(r"\b(?:them|they|those|these)\b", low) else robot      # there is one Tingu

    @staticmethod
    def _unsure(low: str) -> str:
        it = re.search(r"\b" + _IT + r"\b", low)
        what = f'what "{it[0]}" is' if it else "which one you mean"
        return f"I'm not sure {what}. Name it, like \"turn on the corridor lights\". {NOTHING}"

    def overview(self) -> tuple[str, list[str]]:
        """The weather in words, and the lights that Home Assistant can't reach. For the briefing."""
        now, weather = self.ha.state(self.ha.tools()), ""
        for d in now:
            if d["domain"] == "weather" and d["state"] not in ("unavailable", "unknown"):
                weather = d["state"].replace("partlycloudy", "partly cloudy").replace("-", " ").capitalize()
                if d["temperature"] is not None:
                    weather += f", {round(float(d['temperature']))} degrees"
                break
        return weather, [self._label(d) for d in now if d["domain"] == "light" and d["state"] == "unavailable"]

    # ---- Tingu ----
    def _robot(self, low: str, tools: dict, past: list[str]) -> str:
        if re.match(r"(?:is|are)\b", low):
            robots = [d for d in self.ha.state(tools) if d["domain"] == "vacuum"]
            return " ".join(f"{d['name']} is {d['state']}." for d in robots) or "I can't see a vacuum in Home Assistant."
        if CLEAN.match(low):
            return self._clean(low, tools, past)
        rest = re.sub(r"\s+", " ", re.sub(r"\b(?:" + _IT + r"|again)\b", " ", ROBOT.sub(" ", low))).strip()
        if rest in {"start", "turn on", "switch on", "set off", "send out"}:
            self.ha.call("HassVacuumStart", {}, tools)
            return "I told Tingu to start cleaning."
        if rest in {"dock", "stop", "return", "return home", "return to base", "return to dock", "return to the dock",
                    "send home", "send back", "send back home", "send to base", "send to dock", "send to the dock", "send back to the dock",
                    "turn off", "switch off"}:
            self.ha.call("HassVacuumReturnToBase", {}, tools)
            return "I told Tingu to go back to its dock."
        return (f"I can start Tingu, send it to its dock, or have it clean one room. {NOTHING}")

    @staticmethod
    def _room(low: str) -> str:
        room = re.sub(r"\b(?:with|using) (?:tingu|the vacuum)\b|\bagain$", "", CLEAN.sub("", low))
        return re.sub(r"^(?:the|my)\s+", "", re.sub(r"\s+", " ", room).strip())

    def _clean(self, low: str, tools: dict, past: list[str]) -> str:
        room = self._room(low)
        if re.fullmatch(_IT, room):
            if not (past and CLEAN.match(past[0]) and not re.fullmatch(_IT, self._room(past[0]))):
                return self._unsure(low)
            room = self._room(past[0])
        if room in WHOLE:
            self.ha.call("HassVacuumStart", {}, tools)
            return "I told Tingu to start cleaning."
        if room not in ROOMS and (near := _near(room, set(ROOMS))):
            return _offer(f"clean the {near}")
        if room not in ROOMS:
            return f"I didn't understand \"{room}\". Tingu can clean: {', '.join(ROOMS)}. {NOTHING}"
        if "tingu_clean_room" not in tools:
            raise HouseError("Home Assistant doesn't let luwak send Tingu to one room yet")
        self.ha.call("tingu_clean_room", {"area": ROOMS[room]}, tools)
        return f"I told Tingu to clean the {room}."

    # ---- lights ----
    @staticmethod
    def _read(low: str, lights: list[dict]) -> tuple[list[str], list[str], str | None, bool]:
        """What a light command says: rooms, the other words, the brightness, and whether it leans on the one before."""
        rooms, rest = [], f" {low} "
        # Longest name first, so that "bedroom 2" isn't read as "bedroom".
        for area in sorted({a for d in lights for a in d["areas"]}, key=len, reverse=True):
            hit = re.compile(r"(?<!\w)" + re.escape(area.lower()) + r"(?:'s)?(?!\w)")
            if hit.search(rest):
                rooms.append(area)
                rest = hit.sub(" ", rest)
        rest, level = _amount(rest)
        rest = rest.replace(f"{level}%", " ") if level else rest
        leans = not rooms and (not _names_something(low) or bool(re.search(r"\b(?:" + _IT + r"|again)\b", rest)))
        # With a room named, "those bedroom lights" is clear and "turn them on in the bedroom" isn't.
        rest = re.sub(r"\b(?:" + (_IT if leans else "those|these|that|this") + r"|again)\b", " ", rest)
        return rooms, rest.split(), level, leans

    def _same_rooms(self, past: list[str], lights: list[dict], switch: list[str]) -> list[str] | None:
        """The rooms of the last command that named any; an empty list is every light. None: not clear."""
        for low in past:
            rooms, words, _, leans = self._read(low, lights)
            if any(w not in KNOWN for w in words):
                return None                          # that one wasn't understood either
            if leans:
                continue
            if re.match(r"(?:which|what)\b", low) and not ("on" in words and switch == ["off"]):
                return None                          # "them" is only the lights that were on, or off
            return rooms
        return None

    def _lights(self, low: str, tools: dict, past: list[str]) -> str:
        lights = [d for d in self.ha.state(tools) if d["domain"] == "light"]
        rooms, words, level, leans = self._read(low, lights)
        switch = [w for w in words if w in ("on", "off")]
        color = [w for w in words if w in COLORS]
        odd = [w for w in words if w not in KNOWN]
        if leans and not odd:
            rooms = self._same_rooms(past, lights, switch)
            if rooms is None:
                return self._unsure(low)
        chosen = [d for d in lights if not rooms or set(rooms) & set(d["areas"])]
        known = ", ".join(sorted({d["areas"][0] for d in lights if d["areas"]}))
        if not chosen:
            return "I can't see any lights in Home Assistant."
        if odd:
            # A misspelt room is offered and not just taken: the owner may have meant something luwak doesn't know.
            near = _near(odd[0], {w for d in lights for a in d["areas"] for w in a.lower().split() if len(w) > 3}) if len(odd) == 1 else None
            fixed = re.sub(r"(?<!\w)" + re.escape(odd[0]) + r"(?!\w)", near, low) if near else ""
            if near and all(w in KNOWN for w in self._read(fixed, lights)[1]):
                return _offer(fixed)
            return f"I didn't understand \"{' '.join(odd)}\". I know the lights in: {known}. {NOTHING}"

        if re.match(r"(?:is|are|which|what)\b", low):
            want = switch[0] if switch and re.match(r"(?:which|what)", low) else None
            show = [d for d in chosen if want is None or d["state"] == want]
            return "\n".join(f"- {self._label(d)}: {self._say(d)}" for d in show) or f"No lights are {want}."

        if len(switch) > 1 or len(color) > 1 or (switch == ["off"] and (level or color)):
            return f"I can only do one thing at a time. {NOTHING}"
        if level and int(level) > 100:
            return f"Brightness goes from 0 to 100%. {NOTHING}"
        if not (switch or level or color):
            return f"Tell me how bright, like \"dim the bedroom lights to 30%\". {NOTHING}"

        away = [d for d in chosen if d["state"] == "unavailable"]
        if len(away) == len(chosen):
            return f"Home Assistant can't reach {self._names(chosen)}. Check that the power is on. {NOTHING}"
        if level or color:
            tool = "HassLightSet"
            extra = ({"brightness": int(level)} if level else {}) | ({"color": color[0]} if color else {})
        else:
            tool, extra = {"on": "HassTurnOn", "off": "HassTurnOff"}[switch[0]], {}
        target = "off" if switch == ["off"] or (level and int(level) == 0) else "on"
        # One call per light and not one per area, because an unreachable bulb can fail the whole area.
        ready = [d for d in chosen if d not in away]
        problem = ""
        for d in ready:
            try:
                self.ha.call(tool, {"name": d["name"].split(",")[0].strip(), "domain": ["light"], **extra}, tools)
            except HouseError as exc:        # others may have changed already, so carry on and report what's true
                problem = f" ({exc})"

        # Say what the lights did, not what was asked of them.
        late = ready
        for _ in range(3):
            time.sleep(self.pause)
            now = {d["name"]: d["state"] for d in self.ha.state(tools)}
            late = [d for d in ready if now.get(d["name"]) != target]
            if not late:
                break
        done = [d for d in ready if d not in late]
        how = target + (f" at {level}%" if level and target == "on" else "") + (f", {color[0]}" if color else "")
        out = [f"{self._names(done)}: {how}."] if done else []
        if late:
            out.append(f"I sent the command, but Home Assistant doesn't show {self._names(late)} as {target}{problem}.")
        if away:
            out.append(f"Home Assistant can't reach {self._names(away)}.")
        return " ".join(out)

    @staticmethod
    def _label(d: dict) -> str:
        return f"{d['areas'][0]} ({d['name'].split(',')[0]})" if d["areas"] else d["name"].split(",")[0]

    def _names(self, items: list[dict]) -> str:
        return ", ".join(self._label(d) for d in items)

    @staticmethod
    def _say(d: dict) -> str:
        if d["state"] == "unavailable":
            return "can't be reached"
        return d["state"] + (f" at {d['percent']}%" if d["state"] == "on" and d["percent"] else "")
