"""Animated positions, simultaneous people, light takeover and cleanup."""

from copy import deepcopy

import pytest
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError

from custom_components.radar_occupancy import get_manager
from custom_components.radar_occupancy.const import CONF_REMEMBER_BRIGHTNESS
from custom_components.radar_occupancy.simulation import RadarModel
from custom_components.radar_occupancy.simulation_session import SimulationSession
from tests.test_map_mode import Flat, mock_lights


@pytest.fixture
def flat(hass, freezer):
    return Flat(hass, freezer)


async def elapsed(flat, seconds):
    for _ in range(round(seconds * 2)):
        await flat.tick(0.5)


async def start(hass, persons, **options):
    await hass.async_block_till_done()
    await hass.services.async_call(
        "radar_occupancy",
        "start_simulation",
        {"persons": persons, "ignore_restrictions": True, **options},
        blocking=True,
    )
    return get_manager(hass).simulation


async def test_multiple_animated_people_leave_one_behind(hass, flat, monkeypatch):
    await flat.setup(monkeypatch, lights={"bed": "light.bed", "hall": "light.hall"})
    hass.states.async_set("light.bed", "off")
    hass.states.async_set("light.hall", "off")
    manager = get_manager(hass)
    await hass.async_block_till_done()
    before = deepcopy(manager.saved)
    bed, hall = (flat.entries[k].entry_id for k in ("bed", "hall"))
    session = await start(
        hass,
        [
            {
                "id": "Walker",
                "route": [
                    {"room": bed, "x": 1000, "y": 3000, "seconds": 6},
                    {"room": bed, "x": 3500, "y": 1000, "seconds": 4},
                    {"room": hall, "x": 5500, "y": 1000, "seconds": 4},
                    {"room": hall, "x": 5500, "y": 1000, "seconds": 30},
                ],
            },
            {"id": "Sitting", "route": [{"room": bed, "x": 2900, "y": 3000, "seconds": 6}]},
        ],
    )
    await elapsed(flat, 5)
    assert session.sandbox.home.people(bed) == 2
    assert len(session.snapshot()["targets"]) == 2
    await elapsed(flat, 4)
    moving = next(t for t in session.targets if t["person"] == "Walker")
    assert 1000 < moving["map"][0] < 5500
    await elapsed(flat, 7)
    assert session.sandbox.home.people(bed) == 1
    assert session.sandbox.home.people(hall) == 1
    assert session.sandbox.lights.state["light.bed"].occupied
    assert hass.states.get("light.bed").state == "off"
    assert manager.saved == before
    assert manager.home.people(bed) == 0
    await session.stop()
    assert manager.simulation is None


async def test_live_lights_restore_without_writing_sensor_positions(hass, flat, monkeypatch):
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    mock_lights(hass)
    hass.states.async_set("light.bed", "off", {"supported_color_modes": ["brightness"]})
    manager = get_manager(hass)
    bed = flat.entries["bed"].entry_id
    before_inputs = {i: hass.states.get(i).state for i in manager.rooms[bed].inputs}
    session = await start(
        hass, [{"id": "Test", "route": [{"room": bed, "x": 1000, "y": 3000, "seconds": 20}]}], live_lights=True
    )
    await elapsed(flat, 3)
    assert hass.states.get("light.bed").state == "on"
    assert hass.states.get("light.bed").attributes["brightness"] == 102
    assert manager.home.people(bed) == 0
    assert {i: hass.states.get(i).state for i in before_inputs} == before_inputs
    await session.stop()
    await hass.async_block_till_done()
    assert hass.states.get("light.bed").state == "off"
    assert not manager.home.snapshot()["simulation"]["running"]


async def test_master_off_stops_and_restores_live_test(hass, flat, monkeypatch):
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    mock_lights(hass)
    hass.states.async_set("light.bed", "off")
    manager = get_manager(hass)
    await start(
        hass,
        [{"id": "Test", "route": [{"room": flat.entries["bed"].entry_id, "x": 1000, "y": 3000, "seconds": 30}]}],
        live_lights=True,
    )
    await elapsed(flat, 3)
    assert hass.states.get("light.bed").state == "on"
    manager.home.set_setting("light_automation", False)
    await hass.async_block_till_done()
    assert manager.simulation is None
    assert hass.states.get("light.bed").state == "off"
    with pytest.raises(HomeAssistantError):
        await start(hass, [{"id": "Test", "route": [{"seconds": 1}]}], live_lights=True)
    assert manager.simulation is None


async def test_auto_stop_and_duplicate_ids(hass, flat, monkeypatch):
    await flat.setup(monkeypatch)
    person = {"id": "Test", "route": [{"room": flat.entries["bed"].entry_id, "x": 1000, "y": 3000, "seconds": 2}]}
    with pytest.raises(HomeAssistantError):
        await start(hass, [person, person])
    session = await start(hass, [person])
    await elapsed(flat, 3)
    assert not session.running
    assert get_manager(hass).simulation is None


async def test_interpolation_keeps_final_position_and_dropout():
    path = [(4, ("floor", [0, 1000], "room")), (8, ("floor", [2000, 1000], "room")), (10, None)]
    assert SimulationSession.position(path, 6)[1] == [1000, 1000]
    assert SimulationSession.position(path, 9) is None
    assert SimulationSession.position(path, 11) is None


async def test_user_light_change_survives_stop(hass, flat, monkeypatch):
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    mock_lights(hass)
    hass.states.async_set("light.bed", "off")
    session = await start(
        hass,
        [{"id": "Test", "route": [{"room": flat.entries["bed"].entry_id, "x": 1000, "y": 3000, "seconds": 30}]}],
        live_lights=True,
    )
    await elapsed(flat, 3)
    hass.states.async_set("light.bed", "on", {"brightness": 77}, context=Context(user_id="user"))
    await hass.async_block_till_done()
    await session.stop()
    assert hass.states.get("light.bed").state == "on"
    assert hass.states.get("light.bed").attributes["brightness"] == 77


async def test_live_two_people_last_exit_switches_off(hass, flat, monkeypatch):
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    mock_lights(hass)
    hass.states.async_set("light.bed", "off", {"supported_color_modes": ["brightness"]})
    bed, hall = (flat.entries[k].entry_id for k in ("bed", "hall"))
    session = await start(
        hass,
        [
            {
                "id": "First",
                "route": [
                    {"room": bed, "x": 1000, "y": 3000, "seconds": 6},
                    {"room": bed, "x": 3500, "y": 1000, "seconds": 4},
                    {"room": hall, "x": 5500, "y": 1000, "seconds": 4},
                    {"room": hall, "x": 5500, "y": 1000, "seconds": 50},
                ],
            },
            {
                "id": "Second",
                "route": [
                    {"room": bed, "x": 2900, "y": 3000, "seconds": 20},
                    {"room": bed, "x": 3500, "y": 1000, "seconds": 4},
                    {"room": hall, "x": 6500, "y": 1000, "seconds": 4},
                    {"room": hall, "x": 6500, "y": 1000, "seconds": 40},
                ],
            },
        ],
        live_lights=True,
        # Light logic for two people; ideal sensors keep the passages measured.
        sensor_interval=0,
        field_of_view=False,
    )
    await elapsed(flat, 16)
    assert session.sandbox.home.people(bed) == 1
    assert hass.states.get("light.bed").state == "on"
    await elapsed(flat, 30)
    assert session.sandbox.home.people(bed) == 0
    assert hass.states.get("light.bed").state == "off"
    await session.stop()


async def test_live_applies_brightness_to_already_on_light_then_restores(hass, flat, monkeypatch):
    await flat.setup(monkeypatch, lights={"bed": "light.bed"})
    mock_lights(hass)
    hass.states.async_set("light.bed", "on", {"brightness": 200, "supported_color_modes": ["brightness"]})
    session = await start(
        hass,
        [{"id": "Test", "route": [{"room": flat.entries["bed"].entry_id, "x": 1000, "y": 3000, "seconds": 20}]}],
        live_lights=True,
    )
    await elapsed(flat, 3)
    assert hass.states.get("light.bed").attributes["brightness"] == 102
    await session.stop()
    await hass.async_block_till_done()
    assert hass.states.get("light.bed").state == "on"
    assert hass.states.get("light.bed").attributes["brightness"] == 200


async def test_live_preserves_explicit_level_without_state_change(hass, flat, monkeypatch):
    light = "light.bed"
    await flat.setup(monkeypatch, lights={"bed": light}, **{CONF_REMEMBER_BRIGHTNESS: True})
    mock_lights(hass)
    hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    session = await start(
        hass,
        [{"id": "Test", "route": [{"room": flat.entries["bed"].entry_id, "x": 1000, "y": 3000, "seconds": 20}]}],
        live_lights=True,
    )
    await elapsed(flat, 3)
    assert hass.states.get(light).attributes["brightness"] == 102
    assert light not in session.manual
    await hass.services.async_call("light", "turn_on", {"entity_id": light, "brightness": 102}, blocking=True)
    await hass.async_block_till_done()
    await session.stop()
    await hass.async_block_till_done()
    assert hass.states.is_state(light, "on")
    assert light not in get_manager(hass).lights.brightness


WALK = [
    {"room": "bed", "x": 1000, "y": 3000, "seconds": 6},
    {"room": "bed", "x": 3500, "y": 1000, "seconds": 3},
    {"room": "hall", "x": 5500, "y": 1000, "seconds": 2},
    {"room": "hall", "x": 5500, "y": 1000, "seconds": 20},
]


def route(flat, walk):
    return [{**w, "room": flat.entries[w["room"]].entry_id} for w in walk]


async def measure(hass, persons, **options):
    return await hass.services.async_call(
        "radar_occupancy",
        "measure_simulation",
        {"persons": persons, "ignore_restrictions": True, **options},
        blocking=True,
        return_response=True,
    )


async def test_radar_model_reports_own_room_at_its_interval(hass, flat, monkeypatch):
    await flat.setup(monkeypatch)
    manager = get_manager(hass)
    bed, hall = (flat.entries[k].entry_id for k in ("bed", "hall"))
    model = RadarModel(manager, 0.0, interval=1.0, field_of_view=False)
    sensors = {s["room"]: s for s in model.sensors}
    floor = sensors[bed]["floor"]
    # Deep inside the hall: the bedroom sensor does not see through its wall.
    assert not model.sees(sensors[bed], floor, [6500, 1000])
    assert model.sees(sensors[hall], floor, [6500, 1000])
    # In the doorway both report.
    assert model.sees(sensors[bed], floor, [4300, 1000])
    first = model.observe(manager.home, sensors[hall]["next"], [(floor, [5000, 1000])])
    # Between reports the last coordinates stay, as with real ESPHome sensors.
    held = model.observe(manager.home, sensors[hall]["next"] - 0.5, [(floor, [7000, 1000])])
    assert [o[1] for o in first if o[2] == hall] == [o[1] for o in held if o[2] == hall] == [[5000, 1000]]


async def test_measure_reports_light_delay_after_entering(hass, flat, monkeypatch):
    await flat.setup(monkeypatch, lights={"bed": "light.bed", "hall": "light.hall"})
    for light in ("light.bed", "light.hall"):
        hass.states.async_set(light, "off", {"supported_color_modes": ["brightness"]})
    manager = get_manager(hass)
    before = deepcopy(manager.saved)
    ideal = await measure(hass, [{"id": "A", "route": route(flat, WALK)}], sensor_interval=0, field_of_view=False)
    slow = await measure(hass, [{"id": "A", "route": route(flat, WALK)}], sensor_interval=1, field_of_view=False)
    hall = next(e for e in ideal["latency"] if e["room"] == "Hall")
    assert hall["lit"] is not None and hall["lit"] <= 2
    slow_hall = next(e for e in slow["latency"] if e["room"] == "Hall")
    # Reports once a second: the first one right behind the door lights the
    # hall, no later than one report interval after the ideal sensor.
    assert slow_hall["lit"] is not None and slow_hall["lit"] <= hall["lit"] + 1
    assert slow["sensor_interval"] == 1 and not slow["running"]
    assert manager.simulation is None
    assert manager.saved == before
    assert hass.states.get("light.hall").state == "off"
