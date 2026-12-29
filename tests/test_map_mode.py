"""Map mode and light control end to end, on a synthetic floor.

Floor plan (map mm): bedroom left, hall in the middle, bathroom right.
  Bedroom 0..4000 x 0..4000, door at (4000, 1000)
  Hall 4000..8000 x 0..2000, stairs (exit) at (6000, 0)
  Bathroom 8000..11000 x 0..3000, door at (8000, 1000)
Every sensor looks along +Y (heading 90°), so radar = map - sensor location.
"""

import asyncio
from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.radar_occupancy import home as home_module
from custom_components.radar_occupancy import lights as lights_module
from custom_components.radar_occupancy.const import (
    CONF_BRIGHTNESS,
    CONF_KIND,
    CONF_LIGHT,
    CONF_MANUAL_OFF_KEEP,
    CONF_MAP_CAMERA,
    CONF_MAP_ROOM,
    CONF_PRESENCE,
    CONF_REMEMBER_BRIGHTNESS,
    CONF_RUN_ON,
    CONF_X,
    CONF_Y,
    DEFAULTS,
    DOMAIN,
    HOME_DEFAULTS,
    KIND_HOME,
    KIND_ROOM,
)

POLYGONS = {
    "Bedroom": [[0, 0], [4000, 0], [4000, 4000], [0, 4000]],
    "Hall": [[4000, 0], [8000, 0], [8000, 2000], [4000, 2000]],
    "Bathroom": [[8000, 0], [11000, 0], [11000, 3000], [8000, 3000]],
}
SENSORS = {"bed": ("Bedroom", (2000, 0)), "hall": ("Hall", (6000, -500)), "bath": ("Bathroom", (9500, 0))}
FLOOR = {
    "camera": "camera.map",
    "map_id": 7,
    "width": 1100,
    "height": 400,
    "calibration_points": [
        {"vacuum": {"x": 0, "y": 0}, "map": {"x": 0, "y": 0}},
        {"vacuum": {"x": 10000, "y": 0}, "map": {"x": 1000, "y": 0}},
        {"vacuum": {"x": 0, "y": 10000}, "map": {"x": 0, "y": 1000}},
    ],
    "image_path": "/api/radar_occupancy/map/map?v=1",
    "rooms": [
        {"id": i, "name": name, "x": poly[0][0] + 1000, "y": 1000, "polygon": poly, "approach_polygons": []}
        for i, (name, poly) in enumerate(POLYGONS.items(), 1)
    ],
    "passages": [("Bedroom", "Hall", [4000, 1000], 900), ("Bathroom", "Hall", [8000, 1000], 900)],
    "image": b"png",
}


def room_entry(key: str, **options) -> MockConfigEntry:
    name, _ = SENSORS[key]
    return MockConfigEntry(
        domain=DOMAIN,
        title=name,
        data={CONF_KIND: KIND_ROOM},
        options={
            **DEFAULTS,
            CONF_PRESENCE: f"binary_sensor.{key}_presence",
            CONF_X: f"sensor.{key}_x",
            CONF_Y: f"sensor.{key}_y",
            CONF_MAP_CAMERA: "camera.map",
            CONF_MAP_ROOM: name,
            **options,
        },
    )


def mock_lights(hass: HomeAssistant, groups: dict[str, list[str]] | None = None) -> list:
    """light.turn_on/off that change the state like real lights; groups are on if a member is."""
    calls = []

    def sync_groups():
        for group, members in (groups or {}).items():
            on = any(hass.states.is_state(m, "on") for m in members)
            hass.states.async_set(group, "on" if on else "off", {"entity_id": members})

    async def turn_on(call):
        calls.append(("on", dict(call.data)))
        brightness = call.data.get("brightness") or round(call.data.get("brightness_pct", 100) * 2.55)
        hass.states.async_set(
            call.data["entity_id"],
            "on",
            {"brightness": brightness, "supported_color_modes": ["brightness"]},
            context=call.context,
        )
        sync_groups()

    async def turn_off(call):
        calls.append(("off", dict(call.data)))
        ids = call.data["entity_id"]
        for light in [ids] if isinstance(ids, str) else ids:
            hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]}, context=call.context)
            for member in (groups or {}).get(light, []):
                hass.states.async_set(member, "off", {"supported_color_modes": ["brightness"]})
        sync_groups()

    hass.services.async_register("light", "turn_on", turn_on)
    hass.services.async_register("light", "turn_off", turn_off)
    return calls


class Flat:
    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.freezer = hass, freezer
        self.entries: dict[str, MockConfigEntry] = {}

    async def setup(
        self, monkeypatch, lights: dict[str, str] | None = None, per_room: dict | None = None, **room_options
    ) -> None:
        hass = self.hass

        async def fake_load(hass_, camera, neighbours):
            return FLOOR

        monkeypatch.setattr(home_module, "async_load_floor", fake_load)
        hass.states.async_set("camera.map", "idle", {"map_id": 7})
        hass.states.async_set("sun.sun", "below_horizon")
        for key in SENSORS:
            self.gone(key)
        home = MockConfigEntry(
            domain=DOMAIN, title="Flat", data={CONF_KIND: KIND_HOME}, options=dict(HOME_DEFAULTS), unique_id="home"
        )
        home.add_to_hass(hass)
        await hass.config_entries.async_setup(home.entry_id)
        await hass.async_block_till_done()
        for key in SENSORS:
            extra = {**room_options, **(per_room or {}).get(key, {})}
            if lights and key in lights:
                extra.update({CONF_LIGHT: lights[key], CONF_BRIGHTNESS: 40})
                extra.setdefault(CONF_RUN_ON, 15)
            entry = room_entry(key, **extra)
            entry.add_to_hass(hass)
            self.entries[key] = entry
            await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await self.set_fade(0, 0)
        for key, (_, location) in SENSORS.items():
            await hass.services.async_call(
                DOMAIN,
                "set_calibration",
                {
                    "room": self.entries[key].entry_id,
                    "calibration": {"map_id": 7, "location": list(location), "heading": 90},
                },
                blocking=True,
            )
        await hass.services.async_call(
            DOMAIN,
            "set_exit",
            {"room": f"binary_sensor.{SENSORS['hall'][0].lower()}", "x": 6000, "y": 0},
            blocking=True,
        )
        await self.tick(1)

    async def set_fade(self, fade_in: float, fade_out: float) -> None:
        for key, value in (("fade_in", fade_in), ("fade_out", fade_out)):
            await self.hass.services.async_call(
                "number", "set_value", {"entity_id": f"number.flat_{key}", "value": value}, blocking=True
            )

    def at(self, key: str, point) -> None:
        _, (lx, ly) = SENSORS[key]
        self.hass.states.async_set(f"sensor.{key}_x", str(point[0] - lx), {"unit_of_measurement": "mm"})
        self.hass.states.async_set(f"sensor.{key}_y", str(point[1] - ly), {"unit_of_measurement": "mm"})
        self.hass.states.async_set(f"binary_sensor.{key}_presence", "on")

    def gone(self, key: str) -> None:
        self.hass.states.async_set(f"binary_sensor.{key}_presence", "off")
        self.hass.states.async_set(f"sensor.{key}_x", "0", {"unit_of_measurement": "mm"})
        self.hass.states.async_set(f"sensor.{key}_y", "0", {"unit_of_measurement": "mm"})

    def sensor_for(self, point) -> str | None:
        for key, (name, _) in SENSORS.items():
            poly = POLYGONS[name]
            xs, ys = [p[0] for p in poly], [p[1] for p in poly]
            if min(xs) <= point[0] <= max(xs) and min(ys) <= point[1] <= max(ys):
                return key
        if 5800 <= point[0] <= 6200 and -400 <= point[1] < 0:
            return "hall"  # The radar sees the stair threshold being crossed.
        return None

    async def tick(self, seconds: float = 0.5) -> None:
        await self.hass.async_block_till_done()
        self.freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(self.hass)
        await self.hass.async_block_till_done()

    async def walk(self, points, dt: float = 0.5) -> None:
        for point in points:
            seen = self.sensor_for(point)
            for key in SENSORS:
                if key == seen:
                    self.at(key, point)
                else:
                    self.gone(key)
            await self.tick(dt)

    async def idle(self, seconds: float) -> None:
        for key in SENSORS:
            self.gone(key)
        step = 1 if seconds <= 120 else 30
        for _ in range(int(seconds / step)):
            await self.tick(step)

    def people(self, key: str) -> int:
        return self.hass.states.get(f"binary_sensor.{SENSORS[key][0].lower()}").attributes.get("people")

    def occupied(self, key: str) -> bool:
        return self.hass.states.get(f"binary_sensor.{SENSORS[key][0].lower()}").state == "on"


def line(start, end, steps=8):
    return [
        [start[0] + (end[0] - start[0]) * i / steps, start[1] + (end[1] - start[1]) * i / steps]
        for i in range(steps + 1)
    ]


@pytest.fixture
def flat(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Flat:
    return Flat(hass, freezer)


async def test_people_counted_through_doors(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    await flat.setup(monkeypatch)
    state = hass.states.get("binary_sensor.bedroom")
    assert state.attributes["mode"] == "map"
    await flat.walk([[1000, 3000]] * 4)
    assert flat.people("bed") == 1
    await flat.idle(600)  # sits still, the radar loses them
    assert flat.occupied("bed")
    await flat.walk(
        (line([1000, 3000], [3500, 1000], 5) + line([3500, 1000], [5500, 1000], 5))
        + line([5500, 1000], [9500, 1500], 8)
        + [[9500, 1500]] * 3
    )
    assert flat.people("bed") == 0
    assert not flat.occupied("bed")
    assert flat.people("bath") == 1
    assert flat.people("hall") == 0


async def test_second_person_leaving_keeps_still_person(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    await flat.setup(monkeypatch)
    await flat.walk([[1000, 3000]] * 4)
    await flat.idle(60)
    # Someone comes up the stairs, into the bedroom and back out.
    await flat.walk(line([6000, 100], [5500, 1000], 4) + line([5500, 1000], [2000, 1500], 8) + [[2000, 1500]] * 3)
    assert flat.people("bed") == 2
    await flat.walk(line([2000, 1500], [5500, 1000], 8) + [[5500, 1000]] * 3)
    assert flat.people("bed") == 1
    assert flat.occupied("bed")
    await flat.walk(line([5500, 1000], [6000, -200], 4))
    await flat.idle(3)
    assert flat.people("hall") == 0


async def test_overview_release_and_hold(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    await flat.setup(monkeypatch)
    await flat.walk([[1000, 3000]] * 4)
    await flat.idle(5)
    overview = hass.states.get("sensor.flat_overview")
    assert overview.state == "0"  # No live target; occupancy is held separately.
    sensors = {s["room"]: s for s in overview.attributes["sensors"]}
    assert sensors["Bedroom"]["map_ready"] and sensors["Bedroom"]["people"] == 1
    assert sensors["Bedroom"]["visible_people"] == 0
    assert sensors["Bedroom"]["entities"]["hold"] == "switch.bedroom_hold_occupancy"
    doors = {(d["a"], d["b"]) for d in overview.attributes["doors"]}
    assert ("Hall", "outside") in doors and ("Bedroom", "Hall") in doors
    await hass.services.async_call(DOMAIN, "release", {"room": "binary_sensor.bedroom"}, blocking=True)
    await flat.tick(1)
    assert not flat.occupied("bed")
    await flat.walk([[1000, 3000]] * 4)
    assert flat.occupied("bed")
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.bedroom_hold_occupancy"}, blocking=True)
    await flat.idle(3)
    assert not flat.occupied("bed")


async def test_map_mode_off_uses_distance_rule(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    await flat.setup(monkeypatch)
    await flat.walk([[1000, 3000]] * 4)
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.flat_map_mode"}, blocking=True)
    await flat.tick(1)
    assert hass.states.get("binary_sensor.bedroom").attributes["mode"] == "distance"
    await flat.idle(2)
    assert not flat.occupied("bed")  # default door range: every loss is leaving


async def test_door_arrival_lights_a_held_room_movement_does_not(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    mock_lights(hass)
    for light in ("light.bed", "light.bath"):
        hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": "light.bed", "bath": "light.bath"})
    manager = hass.data[DOMAIN]
    manager.home.set_setting("light_automation", False)
    for key in ("bed", "bath"):
        manager.home.tracking.counts[flat.entries[key].entry_id] = 1
    manager.home.set_setting("light_automation", True)
    await flat.idle(2)
    assert hass.states.get("light.bed").state == "off"
    assert hass.states.get("light.bath").state == "off"
    # Moving inside a held room (turning over in bed) switches nothing ...
    await flat.walk([[1000, 3000]] * 4)
    assert hass.states.get("light.bed").state == "off"
    # ... coming in through the door does, even though the count stays held.
    await flat.walk(line([9500, 1500], [5500, 1000], 8) + line([5500, 1000], [9500, 1500], 8) + [[9500, 1500]] * 3)
    assert hass.states.get("light.bath").state == "on"


async def test_daylight_release_lights_a_visible_occupied_room(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    mock_lights(hass)
    hass.states.async_set("light.bed", "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    hass.states.async_set("sun.sun", "above_horizon")
    await flat.walk([[1000, 3000]] * 4)
    assert flat.occupied("bed")
    assert hass.states.get("light.bed").state == "off"
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.bedroom_only_when_dark"}, blocking=True)
    await flat.tick(1)
    assert hass.states.get("light.bed").state == "on"


async def test_manual_off_survives_toilet_trip(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    calls = mock_lights(hass)
    hass.states.async_set("light.bed", "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    await flat.walk([[1000, 3000]] * 4)
    assert ("on", {"entity_id": "light.bed", "brightness_pct": 40}) in calls
    await flat.idle(20)
    # Switched off by hand in bed.
    await hass.services.async_call(
        "light", "turn_off", {"entity_id": "light.bed"}, blocking=True, context=Context(user_id="user")
    )
    await flat.tick(1)
    assert hass.states.get("binary_sensor.bedroom").attributes["light_mode"] == "manual_off"
    calls.clear()
    await flat.walk(
        (line([1000, 3000], [3500, 1000], 5) + line([3500, 1000], [5500, 1000], 5))
        + line([5500, 1000], [9500, 1500], 8)
        + [[9500, 1500]] * 3
    )
    await flat.idle(120)
    await flat.walk(
        line([9500, 1500], [5500, 1000], 8)
        + (line([5500, 1000], [3500, 1000], 5) + line([3500, 1000], [1000, 3000], 5))
        + [[1000, 3000]] * 3
    )
    assert flat.occupied("bed")
    assert not [c for c in calls if c[1]["entity_id"] == "light.bed"], "stays off after the night trip"
    # Switched on by hand: automatic again, off after leaving.
    await flat.idle(20)
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": "light.bed"}, blocking=True, context=Context(user_id="user")
    )
    await flat.tick(1)
    assert hass.states.get("binary_sensor.bedroom").attributes["light_mode"] == "auto"
    await flat.walk((line([1000, 3000], [3500, 1000], 5) + line([3500, 1000], [5500, 1000], 5)) + [[5500, 1000]] * 3)
    await flat.idle(20)
    assert hass.states.get("light.bed").state == "off"


async def test_manual_off_ends_after_empty_time(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    calls = mock_lights(hass)
    hass.states.async_set("light.bed", "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    await flat.walk([[1000, 3000]] * 4)
    await flat.idle(20)
    await hass.services.async_call(
        "light", "turn_off", {"entity_id": "light.bed"}, blocking=True, context=Context(user_id="user")
    )
    await flat.walk((line([1000, 3000], [3500, 1000], 5) + line([3500, 1000], [5500, 1000], 5)) + [[5500, 1000]] * 3)
    await flat.idle(31 * 60)
    calls.clear()
    await flat.walk((line([5500, 1000], [3500, 1000], 5) + line([3500, 1000], [1000, 3000], 5)) + [[1000, 3000]] * 3)
    assert ("on", {"entity_id": "light.bed", "brightness_pct": 40}) in calls


async def test_voice_or_automation_off_counts_like_by_hand(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    """ "Licht aus" by voice or a dashboard slider runs through an automation;
    it must keep the light off just like the wall switch."""
    mock_lights(hass)
    hass.states.async_set("light.bed", "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    await flat.walk([[1000, 3000]] * 4)
    await flat.idle(20)
    automation = Context(parent_id="01AUTOMATION0000000000000")
    await hass.services.async_call("light", "turn_off", {"entity_id": "light.bed"}, blocking=True, context=automation)
    await flat.tick(1)
    assert hass.states.get("binary_sensor.bedroom").attributes["light_mode"] == "manual_off"
    # Turning over in bed does not bring it back.
    await flat.walk([[1200, 3100]] * 6)
    assert hass.states.get("light.bed").state == "off"
    # Brightness chosen through a voice command or slider is remembered as well.
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": "light.bed", "brightness": 200}, blocking=True, context=automation
    )
    await hass.async_block_till_done()
    assert hass.data[DOMAIN].lights.brightness["light.bed"] == 200
    assert hass.states.get("binary_sensor.bedroom").attributes["light_mode"] == "auto"


async def test_light_automation_switch(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    calls = mock_lights(hass)
    hass.states.async_set("light.bed", "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.flat_light_automation"}, blocking=True)
    await flat.walk([[1000, 3000]] * 4)
    assert not calls


async def test_manual_brightness_just_after_entry_survives_fades(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    real_sleep = asyncio.sleep

    async def no_wait(_seconds):
        await real_sleep(0)

    monkeypatch.setattr(lights_module.asyncio, "sleep", no_wait)
    light = "light.bed"
    calls = mock_lights(hass)
    hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": light}, **{CONF_REMEMBER_BRIGHTNESS: True})
    await flat.set_fade(0.5, 0.5)
    await flat.walk([[1000, 3000]] * 4)
    await hass.async_block_till_done(wait_background_tasks=True)
    remembered = hass.data[DOMAIN].lights.brightness
    assert hass.states.get(light).attributes["brightness"] == 102
    assert light not in remembered  # The entry fade was our own.

    # A slider change inside the echo window is still an explicit choice.
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": light, "brightness_pct": 3}, blocking=True, context=Context(user_id="user")
    )
    await hass.async_block_till_done()
    assert remembered[light] == 8
    calls.clear()
    await flat.walk(line([1000, 3000], [3500, 1000], 5) + line([3500, 1000], [5500, 1000], 5) + [[5500, 1000]] * 3)
    await flat.idle(20)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.is_state(light, "off")
    assert any(data.get("brightness") == 1 for service, data in calls if service == "on")
    assert remembered[light] == 8

    await flat.walk(line([5500, 1000], [3500, 1000], 5) + line([3500, 1000], [1000, 3000], 5) + [[1000, 3000]] * 3)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(light).attributes["brightness"] == 8
    assert remembered[light] == 8


async def test_manual_brightness_stops_running_fade(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    light = "light.bed"
    calls = mock_lights(hass)
    hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": light}, **{CONF_REMEMBER_BRIGHTNESS: True})
    await flat.set_fade(0.5, 0.5)
    controller = hass.data[DOMAIN].lights
    real_sleep = asyncio.sleep
    paused, resume = asyncio.Event(), asyncio.Event()

    async def pause_between_steps(_seconds):
        if asyncio.current_task() is fade and calls and not paused.is_set():
            paused.set()
            await resume.wait()
        await real_sleep(0)

    monkeypatch.setattr(lights_module.asyncio, "sleep", pause_between_steps)
    fade = controller.start_fade(light, controller.groups()[light], "enter")
    try:
        await asyncio.wait_for(paused.wait(), timeout=5)
        assert light not in controller.brightness
        await hass.services.async_call(
            "light", "turn_on", {"entity_id": light, "brightness": 8}, blocking=True, context=Context(user_id="user")
        )
    finally:
        resume.set()
        await asyncio.gather(fade, return_exceptions=True)
    await hass.async_block_till_done()
    assert calls[-1] == ("on", {"entity_id": light, "brightness": 8})
    assert controller.brightness[light] == 8


async def test_brightness_command_without_state_change_and_zero(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    light = "light.bed"
    mock_lights(hass)
    hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": light}, **{CONF_REMEMBER_BRIGHTNESS: True})
    await flat.walk([[1000, 3000]] * 4)
    remembered = hass.data[DOMAIN].lights.brightness
    assert light not in remembered
    assert hass.states.get(light).attributes["brightness"] == 102

    # The first command repeats the current level. The second means off.
    # Neither produces a new brightness report from this device.
    async def no_report(call):
        pass

    hass.services.async_register("light", "turn_on", no_report)
    for data in ({"brightness": "102"}, {"brightness": 0}, {"brightness_pct": "40"}):
        await hass.services.async_call(
            "light", "turn_on", {"entity_id": light, **data}, blocking=True, context=Context()
        )
        await hass.async_block_till_done()
        assert remembered[light] == 102


async def test_restore_reports_do_not_replace_brightness(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    light = "light.bed"
    mock_lights(hass)
    hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": light}, **{CONF_REMEMBER_BRIGHTNESS: True})
    controller = hass.data[DOMAIN].lights
    for level in (8, 1):
        await hass.services.async_call("light", "turn_on", {"entity_id": light, "brightness": level}, blocking=True)
        await hass.async_block_till_done()
        assert controller.brightness[light] == level
        for state, reported in (("unavailable", 89), ("off", 1)):
            hass.states.async_set(light, state)
            hass.states.async_set(light, "on", {"brightness": reported})
            await hass.async_block_till_done()
            assert controller.brightness[light] == level
    hass.states.async_set(light, "on", {"brightness": 77})
    await hass.async_block_till_done()
    assert controller.brightness[light] == 77


async def test_group_level_then_individual_adjustment(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    group = "light.bed"
    members = ["light.bed_1", "light.bed_2"]
    mock_lights(hass, {group: members})
    hass.states.async_set(group, "off", {"entity_id": members})
    for member in members:
        hass.states.async_set(member, "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": group}, **{CONF_REMEMBER_BRIGHTNESS: True})
    controller = hass.data[DOMAIN].lights
    await flat.walk([[1000, 3000]] * 4)
    await hass.services.async_call("light", "turn_on", {"entity_id": group, "brightness_pct": 20}, blocking=True)
    await hass.services.async_call("light", "turn_on", {"entity_id": members[1], "brightness": 60}, blocking=True)
    await hass.async_block_till_done()
    assert controller.target_brightness(group, controller.groups()[group]) == {members[0]: 51, members[1]: 60}


async def test_fade_in_steps_and_fade_out_never_switches_on(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    real_sleep = asyncio.sleep

    async def no_wait(_seconds):  # the frozen clock would never let a fade step pass
        await real_sleep(0)

    monkeypatch.setattr(lights_module.asyncio, "sleep", no_wait)
    calls = mock_lights(hass, {"light.bed": ["light.bed_1", "light.bed_2"]})
    hass.states.async_set("light.bed", "off", {"entity_id": ["light.bed_1", "light.bed_2"]})
    for leaf in ("light.bed_1", "light.bed_2"):
        hass.states.async_set(leaf, "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    await flat.set_fade(0.5, 0.5)
    await flat.walk([[1000, 3000]] * 4)
    await hass.async_block_till_done(wait_background_tasks=True)
    steps = [c[1]["brightness"] for c in calls if c[0] == "on" and c[1]["entity_id"] == "light.bed_1"]
    assert len(steps) >= 3 and steps == sorted(steps) and steps[-1] == 102
    # Coming in, the first command already gives usable light (pre-light level).
    assert steps[0] >= round(102 * 0.3)
    # One lamp switched off by hand at the switch; fading out leaves it alone.
    hass.states.async_set("light.bed_2", "off", {"supported_color_modes": ["brightness"]})
    calls.clear()
    await flat.walk((line([1000, 3000], [3500, 1000], 5) + line([3500, 1000], [5500, 1000], 5)) + [[5500, 1000]] * 3)
    await flat.idle(20)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not [c for c in calls if c[0] == "on" and c[1]["entity_id"] == "light.bed_2"]
    assert ("off", {"entity_id": "light.bed"}) in calls


@pytest.mark.parametrize("direction", ["enter", "off"])
async def test_native_fade_uses_interpolated_perceptual_waypoints(hass, flat, monkeypatch, direction):
    real_sleep = asyncio.sleep

    async def no_wait(_seconds):
        await real_sleep(0)

    monkeypatch.setattr(lights_module.asyncio, "sleep", no_wait)
    attrs = {"supported_color_modes": ["brightness"], "supported_features": 32, "brightness": 102}
    hass.states.async_set("light.bed", "off" if direction == "enter" else "on", attrs)
    calls = []

    async def record(call):
        calls.append((call.service, dict(call.data)))
        hass.states.async_set(
            "light.bed",
            "on" if call.service == "turn_on" else "off",
            {**attrs, "brightness": call.data.get("brightness", 102)},
            context=call.context,
        )

    hass.services.async_register("light", "turn_on", record)
    hass.services.async_register("light", "turn_off", record)
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    await flat.set_fade(3, 3)
    controller = hass.data[DOMAIN].lights
    await controller.start_fade("light.bed", controller.groups()["light.bed"], direction)
    values = [data["brightness"] for service, data in calls if service == "turn_on"]
    transitions = [data["transition"] for service, data in calls if service == "turn_on"]
    assert len(values) >= 10, "native interpolation must follow the perceptual curve"
    assert values == sorted(values, reverse=direction == "off")
    if direction == "enter":
        assert values[0] == round(102 * 0.3) and transitions[0] == 0
        assert values[-1] == 102
        transitions = transitions[1:]
    else:
        assert values[-1] == 1
        assert calls[-1][0] == "turn_off"
    assert all(value == 0.2 for value in transitions)
    assert len(transitions) <= 16, "device interpolation must not become a 20 Hz command stream"


@pytest.mark.parametrize(
    ("features", "direction", "threshold"), [(0, "enter", 50), (32, "enter", 50), (32, "approach", 20)]
)
async def test_enter_continues_fade_with_delayed_light_state(hass, flat, monkeypatch, features, direction, threshold):
    real_sleep = asyncio.sleep

    async def no_wait(_seconds):
        await real_sleep(0)

    monkeypatch.setattr(lights_module.asyncio, "sleep", no_wait)
    light = "light.bed"
    hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"], "supported_features": features})
    values = []
    ramped_up = asyncio.Event()

    async def record(call):
        values.append(call.data["brightness"])
        if values[-1] > threshold and not ramped_up.is_set():
            ramped_up.set()
            await asyncio.Event().wait()

    hass.services.async_register("light", "turn_on", record)
    await flat.setup(monkeypatch, lights={"bed": light})
    await flat.set_fade(3, 3)
    controller = hass.data[DOMAIN].lights
    targets = controller.groups()[light]
    first = controller.start_fade(light, targets, direction)
    await asyncio.wait_for(ramped_up.wait(), timeout=5)
    controller.switch_on(light, targets, "enter")
    await controller.fades[light]
    await asyncio.gather(first, return_exceptions=True)

    assert values == sorted(values)
    assert values[-1] == 102


@pytest.mark.parametrize("fade", [0, 10])
async def test_expected_entry_waits_for_lamp_report(hass, flat, monkeypatch, fade):
    """New radar coordinates must not restart the same light command."""
    light = "light.bed"
    hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    values = []

    async def delayed_report(call):
        values.append(call.data["brightness"])

    hass.services.async_register("light", "turn_on", delayed_report)
    await flat.setup(monkeypatch, lights={"bed": light}, **{CONF_REMEMBER_BRIGHTNESS: True})
    await flat.set_fade(fade, 0)
    controller = hass.data[DOMAIN].lights
    controller.brightness[light] = 8
    monkeypatch.setattr(controller.home, "expected", lambda room: room == flat.entries["bed"].entry_id)
    now = lights_module.dt_util.utcnow().timestamp()
    real_sleep = asyncio.sleep

    async def no_wait(_seconds):
        await real_sleep(0)

    monkeypatch.setattr(lights_module.asyncio, "sleep", no_wait)
    for i in range(21):
        controller.evaluate(now + i * 0.01)
        await real_sleep(0)
        await real_sleep(0)
    await hass.async_block_till_done(wait_background_tasks=True)
    expected = list(range(2, 9)) if fade else [8]
    assert values == expected

    # An attribute update while still off does not end the pending command.
    hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"], "brightness": 1})
    await hass.async_block_till_done(wait_background_tasks=True)
    controller.evaluate(now + 9)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert values == expected

    # Repeated predictions do not postpone a retry indefinitely.
    controller.evaluate(now + 12)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert values == expected * 2


def test_legacy_ghost_counts_migrate_once_preserving_occupancy():
    from types import SimpleNamespace
    from unittest.mock import Mock

    manager = SimpleNamespace(hass=None, saved={"map": {"people": {"hall": 14, "bed": 2, "bath": 0}}}, save=Mock())
    home = home_module.Home(manager, SimpleNamespace(entry_id="home"))
    assert home.tracking.counts == {"hall": 1, "bed": 1, "bath": 0}
    manager.save.assert_called_once()
    manager.saved["map"]["people"]["bed"] = 2
    home = home_module.Home(manager, SimpleNamespace(entry_id="home"))
    assert home.people("bed") == 2
    manager.save.assert_called_once()


async def test_own_sensor_near_wrong_wall_keeps_light_on(hass, flat, monkeypatch):
    mock_lights(hass)
    hass.states.async_set("light.bed", "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    for point in [[3700, 1900]] * 4 + [[4600, 1900]] * 8:
        flat.at("bed", point)  # Its projected point is across a wall, not the doorway.
        await flat.tick()
    assert flat.people("bed") == 1
    assert flat.people("hall") == 0
    assert hass.states.get("light.bed").state == "on"
    await flat.idle(60)
    assert flat.people("bed") == 1
    assert hass.states.get("light.bed").state == "on"


async def test_receiving_radar_cannot_be_locked_to_previous_room(hass, flat, monkeypatch):
    """A short observation gap hides the door passage, not the destination."""
    mock_lights(hass)
    hass.states.async_set("light.hall", "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"hall": "light.hall"})
    # Last source sighting and first receiving sighting are close enough for
    # nearest-neighbour matching, but the measured segment misses the door.
    for _ in range(4):
        flat.at("bed", [3700, 1900])
        await flat.tick()
    flat.gone("bed")
    for _ in range(8):
        flat.at("hall", [4600, 1900])
        await flat.tick()
    home = hass.data[DOMAIN].home
    assert home.tracking.observed(flat.entries["hall"].entry_id, home.tracking.last_step)
    assert not home.tracking.observed(flat.entries["bed"].entry_id, home.tracking.last_step)
    assert flat.occupied("hall")
    assert hass.states.get("light.hall").state == "on"
    # No invented wall crossing: the previous room remains held until there
    # is evidence of departure or the configured household limit applies.
    assert flat.occupied("bed")


async def test_far_radar_letting_go_beside_the_door_hands_over(hass, flat, monkeypatch):
    """The hall radar lets go of somebody 0.95 m before the bedroom door, a
    moment after the bedroom radar saw them come in: they moved."""
    await flat.setup(monkeypatch)
    await flat.walk(line([6000, 1300], [4900, 1300], 4) + [[4900, 1300]] * 6)
    assert flat.people("hall") == 1
    for point in ([3500, 800], [3400, 900]):  # the hall radar still holds its last spot
        flat.at("bed", point)
        flat.at("hall", [4900, 1300])
        await flat.tick()
    flat.gone("hall")
    for _ in range(8):
        flat.at("bed", [3300, 1000])
        await flat.tick()
    await flat.idle(10)
    assert flat.people("bed") == 1
    assert flat.people("hall") == 0, "moved into the bedroom, nobody left behind"


async def test_target_seen_through_a_wall_counts_nobody(hass, flat, monkeypatch):
    """The bathroom radar places a still target at the far end of the hall,
    beside the bedroom door where the hall radar cannot look. Its sight line
    misses the bathroom door: seen through the wall, nobody is there."""
    await flat.setup(monkeypatch)
    for _ in range(30):
        flat.at("bath", [4500, 300])
        await flat.tick()
    assert flat.people("hall") == 0


async def test_household_limit_removes_the_place_someone_just_left(
    hass: HomeAssistant, flat: Flat, monkeypatch
) -> None:
    await flat.setup(monkeypatch)
    home = hass.data[DOMAIN].home
    hall = flat.entries["hall"].entry_id
    home.tracking.counts[hall] = 1  # a stale place nobody confirmed for a long time
    await flat.walk([[1000, 3000]] * 4)
    assert flat.people("bed") == 1 and flat.people("hall") == 1
    # Vanishes in the middle of the bedroom (a departure the radar missed) and
    # turns up in the bathroom a few seconds later.
    await flat.idle(4)
    await flat.walk([[9500, 1500]] * 6)
    assert flat.people("bath") == 1
    assert flat.people("bed") == 0, "the person who vanished moved on"
    assert flat.people("hall") == 1, "the limit allows a second, unseen person"


async def test_inflated_counts_shrink_to_the_household(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    await flat.setup(monkeypatch)
    home = hass.data[DOMAIN].home
    for key, n in (("bed", 3), ("hall", 2), ("bath", 3)):
        home.tracking.counts[flat.entries[key].entry_id] = n
    await flat.walk([[9500, 1500]] * 4)
    assert sum(flat.people(k) for k in ("bed", "hall", "bath")) == 2
    assert flat.people("bath") >= 1, "the visible person stays"
    await hass.services.async_call(
        "number", "set_value", {"entity_id": "number.flat_people_in_the_home_at_most", "value": 1}, blocking=True
    )
    await flat.tick(1)
    assert [flat.people(k) for k in ("bed", "hall", "bath")] == [0, 0, 1]


async def test_dropped_switch_on_is_repeated(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    calls = mock_lights(hass)
    hass.states.async_set("light.bed", "off", {"supported_color_modes": ["brightness"]})
    original = hass.services._services["light"]["turn_on"].job.target
    dropped = []

    async def flaky(call):
        if not dropped:
            dropped.append(call)  # the cloud swallowed the first command
            return
        await original(call)

    hass.services.async_register("light", "turn_on", flaky)
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    await flat.walk([[1000, 3000]] * 4)
    assert dropped and hass.states.get("light.bed").state == "off"
    await flat.walk([[1000, 3000]] * 24)
    assert hass.states.get("light.bed").state == "on"
    assert len([c for c in calls if c[0] == "on"]) == 1


async def test_echo_right_in_front_of_the_sensor_is_no_person(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    await flat.setup(monkeypatch)
    _, (lx, ly) = SENSORS["hall"]
    for _ in range(10):
        flat.at("hall", [lx + 10, ly + 200])  # 20 cm in front of the hall sensor
        await flat.tick(0.5)
    assert flat.people("hall") == 0


async def _leave_with_lights_switched_off(hass: HomeAssistant, flat: Flat) -> None:
    """In bed, out to the hall, lights still on: switch everything off by hand and leave."""
    await flat.walk([[1000, 3000]] * 4)
    await flat.walk(line([1000, 3000], [3500, 1000], 6) + line([3500, 1000], [5500, 1000], 6) + [[5500, 1000]] * 3)
    assert hass.states.get("light.bed").state == "on" and hass.states.get("light.hall").state == "on"
    # The radar missed leaving the bedroom: still held there.
    hass.data[DOMAIN].home.tracking.counts[flat.entries["bed"].entry_id] = 1
    await flat.idle(12)
    for light in ("light.bed", "light.hall"):
        await hass.services.async_call(
            "light", "turn_off", {"entity_id": light}, blocking=True, context=Context(user_id="user")
        )
    await flat.tick(1)
    assert hass.states.get("binary_sensor.bedroom").attributes["light_mode"] == "manual_off"
    assert hass.states.get("binary_sensor.hall").attributes["light_mode"] == "manual_off"
    # On the way out the radar loses and finds the person again near the stairs:
    # that is no homecoming, the hall light stays off.
    await flat.walk(line([5500, 1000], [6000, 150], 6))
    assert hass.states.get("light.hall").state == "off"


async def test_hall_off_from_next_room_comes_back_on_entering(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    """ "All lights off" from the bedroom while the hall is still held: with
    "switched off by hand stays off" off, the hall light returns when
    somebody walks in."""
    mock_lights(hass)
    for light in ("light.bed", "light.hall"):
        hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(
        monkeypatch,
        lights={"bed": "light.bed", "hall": "light.hall"},
        per_room={"hall": {CONF_MANUAL_OFF_KEEP: False}},
    )
    await flat.walk(line([5500, 1000], [3500, 1000], 6) + line([3500, 1000], [1000, 3000], 6) + [[1000, 3000]] * 3)
    assert flat.occupied("bed")
    # The hall keeps a person nobody sees any more.
    hass.data[DOMAIN].home.tracking.counts[flat.entries["hall"].entry_id] = 1
    hass.states.async_set("light.hall", "on", {"supported_color_modes": ["brightness"]})
    await flat.idle(12)
    await hass.services.async_call(
        "light", "turn_off", {"entity_id": "light.hall"}, blocking=True, context=Context(user_id="user")
    )
    await flat.tick(1)
    assert hass.states.get("binary_sensor.hall").attributes["light_mode"] == "auto"
    await flat.idle(60)
    await flat.walk(line([1000, 3000], [3500, 1000], 6) + line([3500, 1000], [5500, 1000], 6) + [[5500, 1000]] * 3)
    assert hass.states.get("light.hall").state == "on", "the hall light comes back"


async def test_lights_come_back_when_returning_after_hours(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    mock_lights(hass)
    for light in ("light.bed", "light.hall"):
        hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": "light.bed", "hall": "light.hall"})
    await _leave_with_lights_switched_off(hass, flat)
    await flat.idle(3 * 3600)
    assert hass.states.get("light.hall").state == "off"
    await flat.walk(line([6000, 150], [5500, 1000], 6) + [[5500, 1000]] * 3)
    assert hass.states.get("light.hall").state == "on", "back home: hall light on"
    await flat.walk(line([5500, 1000], [3500, 1000], 6) + line([3500, 1000], [1000, 3000], 6) + [[1000, 3000]] * 3)
    assert hass.states.get("light.bed").state == "on", "bedroom light follows"


async def test_hall_light_on_after_a_short_errand(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    mock_lights(hass)
    for light in ("light.bed", "light.hall"):
        hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": "light.bed", "hall": "light.hall"})
    await _leave_with_lights_switched_off(hass, flat)
    await flat.idle(20 * 60)
    await flat.walk(line([6000, 150], [5500, 1000], 6) + [[5500, 1000]] * 3)
    assert hass.states.get("light.hall").state == "on", "coming in from outside ends switched off by hand"


async def test_slow_entry_after_all_off_with_held_rooms(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    mock_lights(hass)
    lights = {"hall": "light.hall", "bath": "light.office", "bed": "light.bed"}
    for light in lights.values():
        hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights=lights, per_room={"hall": {CONF_MANUAL_OFF_KEEP: False}})
    hass.data[DOMAIN].home.max_people = 3
    # Missed departures. The office radar still reports a target during the absence.
    tracking = hass.data[DOMAIN].home.tracking
    for entry in flat.entries.values():
        tracking.counts[entry.entry_id] = 1
    flat.at("bath", [9700, 1300])
    await flat.tick(12)
    await flat.tick(12)
    await hass.services.async_call("light", "turn_off", {"entity_id": "light.bed"}, blocking=True)
    await hass.services.async_call("light", "turn_off", {"entity_id": list(lights.values())}, blocking=True)
    await flat.tick(6800)
    assert flat.occupied("hall") and flat.occupied("bath")
    assert hass.states.get("binary_sensor.bathroom").attributes["light_mode"] == "manual_off"
    # Restoring saved light state retains the distinction between the two kinds of hold.
    restored = lights_module.LightController(hass.data[DOMAIN])
    assert restored.state["light.office"].all_off_at is not None
    assert restored.state["light.bed"].all_off_at is None
    # Initially stationary at the threshold. Only subsequent movement confirms entry.
    for y in (120, 110, 110):
        flat.at("hall", [6000, y])
        await flat.tick(0.5)
    assert hass.states.get("light.hall").state == "off"
    assert hass.states.get("binary_sensor.bathroom").attributes["light_mode"] == "manual_off"
    flat.at("hall", [6000, 300])
    await flat.tick(1)
    assert hass.states.get("light.hall").state == "on"
    assert hass.states.get("binary_sensor.bathroom").attributes["light_mode"] == "auto"
    assert hass.states.get("light.office").state == "off"
    assert hass.states.get("binary_sensor.bedroom").attributes["light_mode"] == "manual_off"
    # A previous individual switch-off survives. Only entering the office lights it.
    flat.gone("bath")
    await flat.tick(4)
    await flat.walk(line([6000, 300], [9500, 1000], 10) + [[9500, 1000]] * 3)
    assert hass.states.get("light.office").state == "on"
    assert hass.states.get("light.bed").state == "off"


@pytest.mark.parametrize("individual_after", [True, False])
async def test_homecoming_respects_individual_off_and_partial_lists(
    hass: HomeAssistant, flat: Flat, monkeypatch, individual_after
) -> None:
    mock_lights(hass)
    lights = {"hall": "light.hall", "bath": "light.bath", "bed": "light.bed"}
    for light in lights.values():
        hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights=lights)
    await flat.walk([[1000, 3000]] * 4)
    ids = list(lights.values()) if individual_after else ["light.hall", "light.bed"]
    await hass.services.async_call("light", "turn_off", {"entity_id": ids}, blocking=True)
    if individual_after:
        await hass.services.async_call("light", "turn_off", {"entity_id": "light.bed"}, blocking=True)
    await flat.idle(20)
    await flat.walk(line([6000, 100], [6000, 1000], 4))
    assert hass.data[DOMAIN].home.tracking.last_homecoming is not None
    assert hass.states.get("binary_sensor.bedroom").attributes["light_mode"] == "manual_off"
    assert hass.states.get("light.bed").state == "off"


@pytest.fixture
def instant_fades(monkeypatch):
    real_sleep = asyncio.sleep

    async def no_wait(_seconds):  # the frozen clock would never let a fade step pass
        await real_sleep(0)

    monkeypatch.setattr(lights_module.asyncio, "sleep", no_wait)


@pytest.mark.parametrize("report", ["delayed", "manual", "expired", "unrelated"])
async def test_entry_while_last_group_member_is_switching_off(hass, flat, monkeypatch, report):
    """The group still reports on at entry. Its old off command arrives later."""
    group = "light.hall"
    first, last = "light.one", "light.two"
    members = [first, last]
    calls = mock_lights(hass, {group: members})
    hass.states.async_set(group, "on", {"entity_id": members})
    attrs = {"supported_color_modes": ["brightness"]}
    for light in members:
        hass.states.async_set(light, "on", {**attrs, "brightness": 80})
    await flat.setup(
        monkeypatch, lights={"hall": group}, **{CONF_REMEMBER_BRIGHTNESS: True, CONF_MANUAL_OFF_KEEP: False}
    )
    await flat.set_fade(10, 4)
    controller = hass.data[DOMAIN].lights
    controller.brightness.update({first: 80, last: 120})
    st = controller.state[group]
    st.owned = True
    off = []
    waiting, resume = asyncio.Event(), asyncio.Event()
    real_sleep = asyncio.sleep

    async def delayed_off(call):
        off.append(call.context)
        hass.states.async_set(first, "off", attrs, context=call.context)

    async def sleep(seconds):
        if seconds == 5:
            waiting.set()
            await resume.wait()
        await real_sleep(0)

    hass.services.async_register("light", "turn_off", delayed_off)
    monkeypatch.setattr(lights_module.const, "OFF_RETRY_DELAY", 5)
    monkeypatch.setattr(lights_module.asyncio, "sleep", sleep)
    controller.maybe_switch_off(group, st, lights_module.dt_util.utcnow().timestamp())
    task = st.off_task
    try:
        await asyncio.wait_for(waiting.wait(), timeout=5)
        assert len(off) == 2 and hass.states.is_state(group, "on")
        calls.clear()
        flat.freezer.tick(timedelta(seconds=3.3))
        controller.home.tracking.counts[flat.entries["hall"].entry_id] = 1
        controller.evaluate(lights_module.dt_util.utcnow().timestamp())
    finally:
        resume.set()
        await asyncio.gather(task, return_exceptions=True)
    await hass.async_block_till_done()
    assert [hass.states.get(m).attributes.get("brightness") for m in members] == [80, 120]
    assert len(off) == 2
    flat.freezer.tick(timedelta(seconds=11 if report == "expired" else 0.84))
    if report == "manual":
        await hass.services.async_call("light", "turn_off", {"entity_id": group}, blocking=True)
    for context in [Context()] if report == "unrelated" else reversed(off[:2]):
        calls.clear()
        for light in members:
            hass.states.async_set(light, "off", attrs, context=context)
        hass.states.async_set(group, "off", {"entity_id": members}, context=context)
        await hass.async_block_till_done()
        if report != "delayed":
            assert not calls and hass.states.is_state(group, "off")
        else:
            assert [hass.states.get(m).attributes.get("brightness") for m in members] == [80, 120]
            assert st.owned and st.last_off_try is None
            assert len(calls) == 2


async def test_entry_after_reversing_fade_does_not_dim_again(hass, flat, monkeypatch, instant_fades):
    """The device still reports the last low step when the person reaches the door."""
    light = "light.hall"
    hass.states.async_set(light, "on", {"brightness": 1, "supported_color_modes": ["brightness"]})
    values = []

    async def delayed_report(call):
        values.append(call.data["brightness"])

    hass.services.async_register("light", "turn_on", delayed_report)
    await flat.setup(monkeypatch, lights={"hall": light}, **{CONF_REMEMBER_BRIGHTNESS: True})
    await flat.set_fade(10, 4)
    controller = hass.data[DOMAIN].lights
    hall = flat.entries["hall"].entry_id
    now = lights_module.dt_util.utcnow().timestamp()
    controller.start_fade(light, controller.groups()[light], "off")
    controller.home.tracking.approaching[hall] = now
    controller.evaluate(now)
    await hass.async_block_till_done()
    assert values == [102]
    controller.home.tracking.counts[hall] = 1
    controller.evaluate(now + 1)
    await hass.async_block_till_done()
    assert values == [102]


@pytest.mark.parametrize("next_room", [False, True])
async def test_hall_run_on_without_hall_radar(hass, flat, monkeypatch, instant_fades, next_room):
    """The only way out leads into the hall. Its own radar misses the whole trip."""
    mock_lights(hass)
    hass.states.async_set("light.hall", "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"hall": "light.hall"}, per_room={"hall": {CONF_RUN_ON: 240}})
    await flat.walk([[1500, 1000]] * 4 + line([1500, 1000], [3700, 1000], 5))
    await flat.idle(4)
    if next_room:
        await flat.walk([[8300, 1000]] * 4)
        assert flat.occupied("bath")
    assert flat.occupied("bed") is not next_room
    assert not flat.occupied("hall")
    assert hass.states.get("light.hall").attributes["brightness"] == 102
    await flat.tick(235)
    assert hass.states.is_state("light.hall", "on")
    await flat.tick(6)
    assert hass.states.is_state("light.hall", "off")


async def test_turning_back_at_only_door_keeps_short_pre_light(hass, flat, monkeypatch, instant_fades):
    mock_lights(hass)
    hass.states.async_set("light.hall", "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"hall": "light.hall"}, per_room={"hall": {CONF_RUN_ON: 240}})
    await flat.walk([[1500, 1000]] * 4 + line([1500, 1000], [3700, 1000], 5))
    assert hass.states.is_state("light.hall", "on")
    await flat.walk(line([3700, 1000], [1500, 1000], 5))
    await flat.idle(25)
    assert hass.states.is_state("light.hall", "off")
    assert flat.occupied("bed") and not flat.occupied("hall")


async def test_return_through_unseen_hall_restarts_run_on(hass, flat, monkeypatch, instant_fades):
    calls = mock_lights(hass)
    hass.states.async_set("light.hall", "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"hall": "light.hall"}, per_room={"hall": {CONF_RUN_ON: 240}})
    await flat.walk(line([1500, 1000], [3700, 1000], 5))
    await flat.idle(4)
    await flat.walk(line([8300, 1000], [9500, 1000], 5))
    await flat.idle(50)
    assert hass.states.is_state("light.hall", "on")
    calls.clear()
    await flat.walk(line([9500, 1000], [8300, 1000], 5))
    await flat.idle(4)
    await flat.walk([[3700, 1000]] * 4)
    await flat.tick(235)
    assert flat.occupied("bed") and not flat.occupied("hall")
    assert hass.states.is_state("light.hall", "on")
    assert not calls  # Reuse the current level without starting another fade.
    await flat.tick(6)
    assert hass.states.is_state("light.hall", "off")


async def test_passage_keeps_pending_full_pre_light(hass, flat, monkeypatch, instant_fades):
    monkeypatch.setattr(home_module, "covers", lambda *args, **kwargs: False)
    calls = []

    async def delayed_report(call):
        calls.append(call.data["brightness_pct"])

    hass.services.async_register("light", "turn_on", delayed_report)
    hass.states.async_set("light.hall", "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"hall": "light.hall"}, per_room={"hall": {CONF_RUN_ON: 240}})
    await flat.walk(line([1500, 1000], [3700, 1000], 5))
    await flat.idle(4)
    assert calls.count(40) == 1
    hass.states.async_set("light.hall", "on", {"brightness": 102})
    await flat.idle(30)
    assert hass.states.is_state("light.hall", "on")
    assert hass.states.get("binary_sensor.hall").attributes["light_owned"]


@pytest.mark.parametrize("manual_on", [True, False])
async def test_inferred_passage_respects_manual_light_and_daylight(hass, flat, monkeypatch, manual_on):
    calls = mock_lights(hass)
    hass.states.async_set("light.hall", "on" if manual_on else "off")
    await flat.setup(monkeypatch, lights={"hall": "light.hall"})
    if not manual_on:
        hass.states.async_set("sun.sun", "above_horizon")
    await flat.walk(line([1500, 1000], [3700, 1000], 5))
    await flat.idle(30)
    assert not calls
    assert not hass.states.get("binary_sensor.hall").attributes["light_owned"]


async def test_lost_at_unseen_door_lights_next_room_without_moving_anyone(
    hass: HomeAssistant, flat: Flat, monkeypatch, instant_fades
) -> None:
    # No sensor sees behind the doors: whoever vanishes at the bedroom door
    # walking towards it gets the hall lit at once, at full brightness.
    monkeypatch.setattr(home_module, "covers", lambda *args, **kwargs: False)
    calls = mock_lights(hass)
    for light in ("light.bed", "light.hall"):
        hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": "light.bed", "hall": "light.hall"})
    await flat.walk([[1500, 1000]] * 4 + line([1500, 1000], [3700, 1000], 5))
    calls.clear()
    await flat.idle(2)
    hall = [c[1] for c in calls if c[0] == "on" and c[1]["entity_id"] == "light.hall"]
    assert hall and hall[-1]["brightness_pct"] == 40
    # Nobody counted in the hall, the bedroom stays held with its light on.
    assert flat.occupied("bed") and not flat.occupied("hall")
    assert hass.states.get("light.bed").state == "on"
    # The hall's 15 s run-on expires without changing the held occupancy.
    await flat.idle(25)
    assert hass.states.get("light.hall").state == "off"
    assert hass.states.get("light.bed").state == "on"


async def test_map_that_failed_at_start_is_loaded_again(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    # The robot's camera entity exists but is not ready yet when the maps load.
    attempts = []

    async def flaky_load(hass_, camera, neighbours):
        attempts.append(camera)
        if len(attempts) == 1:
            raise HomeAssistantError("Camera not found")
        return FLOOR

    await flat.setup(monkeypatch)
    manager = hass.data[DOMAIN]
    monkeypatch.setattr(home_module, "async_load_floor", flaky_load)
    manager.home.floors.clear()
    manager.home.reload_maps()
    await hass.async_block_till_done()
    assert manager.home.errors
    for _ in range(16):
        await flat.tick(1)
    assert not manager.home.errors
    assert manager.home.floors


async def test_voice_off_right_after_switch_on_stays_off(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    # Coming into the bedroom and saying "light off" at once: within the
    # seconds after our own switch-on a state report looks like its echo.
    calls = mock_lights(hass)
    hass.states.async_set("light.bed", "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    await flat.walk([[1000, 3000]] * 4)
    assert hass.states.get("light.bed").state == "on"
    voice = Context(parent_id="01VOICESCRIPT000000000000")
    await hass.services.async_call("light", "turn_off", {"entity_id": "light.bed"}, blocking=True, context=voice)
    await flat.tick(1)
    assert hass.states.get("binary_sensor.bedroom").attributes["light_mode"] == "manual_off"
    calls.clear()
    # Out to the bathroom and back: the light stays off.
    await flat.walk(
        (line([1000, 3000], [3500, 1000], 5) + line([3500, 1000], [5500, 1000], 5))
        + line([5500, 1000], [9500, 1500], 8)
        + [[9500, 1500]] * 3
    )
    await flat.idle(60)
    await flat.walk(
        line([9500, 1500], [5500, 1000], 8)
        + (line([5500, 1000], [3500, 1000], 5) + line([3500, 1000], [1000, 3000], 5))
        + [[1000, 3000]] * 3
    )
    assert flat.occupied("bed")
    assert not [c for c in calls if c[0] == "on" and c[1]["entity_id"] == "light.bed"]


async def test_manual_off_survives_sleeper_dropped_by_household_limit(
    hass: HomeAssistant, flat: Flat, monkeypatch
) -> None:
    # Somebody asleep is not seen for hours; when the household limit gives
    # their place to someone seen elsewhere, the bedroom is "empty" without
    # anybody having left. Turning over later must not bring the light back.
    calls = mock_lights(hass)
    hass.states.async_set("light.bed", "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    manager = hass.data[DOMAIN]
    manager.home.set_setting("max_people", 1)
    await flat.walk([[1000, 3000]] * 4)
    await flat.idle(20)
    await hass.services.async_call(
        "light", "turn_off", {"entity_id": "light.bed"}, blocking=True, context=Context(user_id="user")
    )
    await flat.tick(1)
    await flat.idle(60)
    await flat.walk([[9500, 1500]] * 8)
    assert not flat.occupied("bed")
    await flat.idle(40 * 60)
    calls.clear()
    await flat.walk([[1200, 3100]] * 6)
    assert flat.occupied("bed")
    assert not [c for c in calls if c[0] == "on" and c[1]["entity_id"] == "light.bed"]
    assert hass.states.get("binary_sensor.bedroom").attributes["light_mode"] == "manual_off"


def test_foreign_radar_ghost_in_a_room_its_own_radar_watches_is_dropped():
    from custom_components.radar_occupancy.home import without_foreign_ghosts

    rooms = {
        "bath": {"floor": "f", "polygon": [[0, 0], [3000, 0], [3000, 3000], [0, 3000]]},
        "kitchen": {"floor": "f", "polygon": [[3000, 0], [7000, 0], [7000, 3000], [3000, 3000]]},
    }
    coverage = [("f", "bath", None, "ceiling", [1500, 1500]), ("f", "kitchen", None, "ceiling", [5000, 1500])]
    ghost = ("f", [1400, 1600], None, "kitchen")
    assert without_foreign_ghosts([ghost], rooms, coverage, {"bath", "kitchen"}) == []
    # The bathroom radar sees somebody there: the kitchen radar's view counts.
    seen = ("f", [1300, 1500], "bath", "bath")
    assert ghost in without_foreign_ghosts([ghost, seen], rooms, coverage, {"bath", "kitchen"})
    # Bathroom radar offline: nobody watches, the sighting stays.
    assert without_foreign_ghosts([ghost], rooms, coverage, {"kitchen"}) == [ghost]


async def test_ignore_zone_is_never_a_person(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    await flat.setup(monkeypatch)
    _, (lx, ly) = SENSORS["bed"]
    printer = [1000, 3000]
    await hass.services.async_call(
        DOMAIN,
        "set_ignore_zone",
        {"room": flat.entries["bed"].entry_id, "x": printer[0] - lx, "y": printer[1] - ly, "radius": 400},
        blocking=True,
    )
    await flat.walk([[1100, 3050]] * 8)  # the printer, slightly jittering
    assert hass.states.get("binary_sensor.bedroom").state == "off"
    await flat.walk([[2500, 1500]] * 4)  # somebody elsewhere in the room
    assert hass.states.get("binary_sensor.bedroom").state == "on"
    assert hass.data[DOMAIN].home.data["ignore"][flat.entries["bed"].entry_id] == [
        [printer[0] - lx, printer[1] - ly, 400]
    ]


async def test_release_while_only_the_printer_is_seen(hass: HomeAssistant, flat: Flat, monkeypatch) -> None:
    await flat.setup(monkeypatch)
    _, (lx, ly) = SENSORS["bed"]
    bed = flat.entries["bed"].entry_id
    await flat.walk([[2500, 1500]] * 4)
    assert flat.people("bed") == 1
    await hass.services.async_call(
        DOMAIN, "set_ignore_zone", {"room": bed, "x": 1000 - lx, "y": 3000 - ly, "radius": 400}, blocking=True
    )
    # Its presence output stays on for the printer alone: release still works.
    await flat.walk([[1100, 3050]] * 4)
    await hass.services.async_call(DOMAIN, "release", {"room": "binary_sensor.bedroom"}, blocking=True)
    await flat.tick(1)
    assert flat.people("bed") == 0
    # Somebody outside the zone: refused.
    await flat.walk([[2500, 1500]] * 4)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(DOMAIN, "release", {"room": "binary_sensor.bedroom"}, blocking=True)


@pytest.mark.parametrize("signal", ["approaching", "expected"])
async def test_hall_prediction_interrupts_fade_before_entry(hass, flat, monkeypatch, instant_fades, signal):
    """Turn back towards the hall during its fade, but never cross the threshold."""
    light = "light.hall"
    calls = mock_lights(hass)
    hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"hall": light}, **{CONF_REMEMBER_BRIGHTNESS: True})
    await flat.walk([[5500, 1000]] * 4 + line([5500, 1000], [1500, 1000], 10))
    assert flat.occupied("bed") and not flat.occupied("hall")
    assert hass.states.get(light).attributes["brightness"] == 102
    await flat.set_fade(0, 0.5)
    hall = flat.entries["hall"].entry_id
    prediction_at = None

    def prediction(room):
        nonlocal prediction_at
        if room != hall:
            return False
        if prediction_at is None and 1 < hass.states.get(light).attributes.get("brightness", 0) < 20:
            prediction_at = len(calls)
        return prediction_at is not None

    with monkeypatch.context() as patch:
        patch.setattr(hass.data[DOMAIN].home, signal, prediction)
        await flat.tick(16)  # The hall's 15 s run-on expires.
        assert prediction_at is not None
        await flat.tick(1)
        assert not flat.occupied("hall")
        # Immediately usable light, no intervening off or restart on repeated sightings.
        assert len(calls[prediction_at:]) == 1
        service, data = calls[prediction_at]
        assert service == "on" and data["brightness"] >= round(102 * 0.3)
        if signal == "expected":
            assert data["brightness"] == 102

    await flat.tick(25)
    assert hass.states.is_state(light, "off")


@pytest.mark.parametrize("signal", ["approaching", "expected"])
async def test_hall_prediction_leaves_manual_light_alone(hass, flat, monkeypatch, instant_fades, signal):
    light = "light.hall"
    calls = mock_lights(hass)
    hass.states.async_set(light, "on", {"brightness": 12, "supported_color_modes": ["brightness"]})
    await flat.setup(monkeypatch, lights={"hall": light})
    with monkeypatch.context() as patch:
        patch.setattr(hass.data[DOMAIN].home, signal, lambda room: room == flat.entries["hall"].entry_id)
        await flat.tick(1)
    await flat.tick(25)
    assert not calls
    assert hass.states.get(light).attributes["brightness"] == 12
