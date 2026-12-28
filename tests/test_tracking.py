"""Map-mode people counting, modelled on situations from a real flat with two people."""

import unittest

from custom_components.radar_occupancy.tracking import OUTSIDE, Door, Presence

# Grundriss (mm): Schlafzimmer links, Gang in der Mitte, Bad rechts.
#   Schlafzimmer 0..4000 x 0..4000, Tür bei (4000, 1000)
#   Gang 4000..8000 x 0..2000, Treppe/Wohnungstür bei (6000, 0)
#   Bad 8000..11000 x 0..3000, Tür bei (8000, 1000)
ROOMS = {
    "Schlafzimmer": {"floor": "oben", "polygon": [[0, 0], [4000, 0], [4000, 4000], [0, 4000]]},
    "Gang": {"floor": "oben", "polygon": [[4000, 0], [8000, 0], [8000, 2000], [4000, 2000]]},
    "Bad": {"floor": "oben", "polygon": [[8000, 0], [11000, 0], [11000, 3000], [8000, 3000]]},
}


def doors(gang_covered=True):
    return [
        Door("Schlafzimmer", "Gang", "oben", [4000, 1000], gang_covered),
        Door("Bad", "Gang", "oben", [8000, 1000], gang_covered),
        Door("Gang", OUTSIDE, "oben", [6000, 0], False),
    ]


class PresenceTests(unittest.TestCase):
    def setUp(self):
        self.p = Presence(ROOMS, doors())
        self.t = 0.0

    def run_path(self, points, dt=0.5, extra=()):
        for point in points:
            self.t += dt
            obs = [("oben", point)] if point else []
            self.p.step(self.t, obs + [("oben", e) for e in extra])

    def idle(self, seconds, extra=()):
        for _ in range(int(seconds / 0.5)):
            self.t += 0.5
            self.p.step(self.t, [("oben", e) for e in extra])

    def walk(self, start, end, steps=8):
        return [
            [start[0] + (end[0] - start[0]) * i / steps, start[1] + (end[1] - start[1]) * i / steps]
            for i in range(steps + 1)
        ]

    def test_still_person_stays_counted_for_hours(self):
        self.run_path([[1500, 2500]] * 4)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)
        self.idle(4 * 3600)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)

    def test_walking_through_door_moves_person(self):
        self.run_path([[1500, 1000]] * 3 + self.walk([1500, 1000], [5500, 1000]) + [[5500, 1000]] * 3)
        self.assertEqual(self.p.count("Schlafzimmer"), 0)
        self.assertEqual(self.p.count("Gang"), 1)

    def test_two_people_one_leaves_other_stays_lit(self):
        # Person 1 sitzt still im Schlafzimmer (wird verloren), Person 2 kommt und geht.
        self.run_path([[1000, 3000]] * 4)
        self.idle(60)
        self.run_path(
            [[6000, 300]] * 3
            + self.walk([6000, 300], [4400, 1000], 4)
            + self.walk([3600, 1000], [2000, 1500], 4)
            + [[2000, 1500]] * 3
        )
        self.assertEqual(self.p.count("Schlafzimmer"), 2)
        self.run_path(self.walk([2000, 1500], [5500, 1000]) + [[5500, 1000]] * 3)
        self.assertEqual(self.p.count("Schlafzimmer"), 1, "Die still sitzende Person bleibt.")

    def test_presence_elsewhere_does_not_empty_room(self):
        self.run_path([[1000, 3000]] * 4)
        self.idle(30)
        self.run_path([[10000, 2000]] * 20)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)
        self.assertEqual(self.p.count("Bad"), 1)

    def test_vanishing_at_unseen_door_moves_person_after_short_wait(self):
        self.p.configure(ROOMS, doors(gang_covered=False))
        self.run_path(self.walk([1500, 1000], [4300, 1000], 6))
        self.idle(1)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)
        self.idle(4)
        self.assertEqual(self.p.count("Schlafzimmer"), 0)
        self.assertEqual(self.p.count("Gang"), 1)

    def test_vanishing_at_covered_door_without_sighting_holds(self):
        self.run_path(self.walk([1500, 1000], [3700, 1000], 6))
        self.idle(20)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)
        self.assertEqual(self.p.count("Gang"), 0)

    def test_covered_door_pairs_vanish_and_appearance(self):
        self.run_path(self.walk([1500, 1000], [3700, 1000], 6))
        self.idle(3)
        self.run_path([[4600, 1000]] * 4)
        self.assertEqual(self.p.count("Schlafzimmer"), 0)
        self.assertEqual(self.p.count("Gang"), 1)

    def test_vanishing_a_metre_before_door_holds_even_if_unseen(self):
        self.p.configure(ROOMS, doors(gang_covered=False))
        self.run_path(self.walk([1000, 1000], [3000, 1000], 6))
        self.idle(30)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)

    def test_standing_still_near_door_holds(self):
        self.run_path([[3700, 1000]] * 6)
        self.idle(30)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)
        self.assertNotIn("Gang", self.p.passages)

    def test_multiple_exits_require_evidence_of_the_route(self):
        self.p.configure(ROOMS, [*doors(), Door("Schlafzimmer", OUTSIDE, "oben", [0, 3000])])
        self.run_path(self.walk([1500, 1000], [3700, 1000], 6))
        self.idle(4)
        self.assertNotIn("Gang", self.p.passages)
        self.run_path([[8300, 1000]] * 4)
        self.assertIn("Gang", self.p.passages)
        self.assertNotIn("Gang", self.p.arrivals)
        self.assertEqual(self.p.count("Gang"), 0)

    def test_near_door_dropout_does_not_add_people(self):
        for _ in range(5):
            self.run_path([[3700, 1000]] * 4)
            self.idle(4)
            self.assertEqual(self.p.count("Schlafzimmer"), 1)
        self.run_path(self.walk([3700, 1000], [5500, 1000], 6))
        self.assertEqual(self.p.count("Schlafzimmer"), 0)
        self.assertEqual(self.p.count("Gang"), 1)

    def test_repeated_trip_through_unseen_hall_conserves_people(self):
        self.p.configure(ROOMS, doors(gang_covered=False))
        self.run_path([[2000, 1000]] * 4)
        for _ in range(5):
            self.run_path(self.walk([2000, 1000], [3700, 1000], 6))
            self.idle(5)
            self.run_path([[8500, 1000]] * 4 + self.walk([8500, 1000], [9500, 1000], 4))
            self.assertEqual(self.p.count("Gang"), 0)
            self.assertEqual(self.p.count("Bad"), 1)
            self.run_path(self.walk([9500, 1000], [8300, 1000], 6))
            self.idle(5)
            self.run_path([[3500, 1000]] * 4 + self.walk([3500, 1000], [2000, 1000], 4))
            self.assertEqual(self.p.count("Gang"), 0)
            self.assertEqual(self.p.count("Schlafzimmer"), 1)

    def test_seen_through_wall_does_not_change_room(self):
        # Tür ganz unten; das Ziel springt an der Wand rechnerisch in den Gang.
        self.p.configure(ROOMS, [Door("Schlafzimmer", "Gang", "oben", [4000, 100])])
        self.run_path([[3700, 1900]] * 3 + [[4300, 1900]] * 6 + [[3700, 1900]] * 2)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)
        self.assertEqual(self.p.count("Gang"), 0)

    def test_toilet_trip_and_return(self):
        self.run_path([[1000, 3000]] * 4)
        self.run_path(
            (self.walk([1000, 3000], [3500, 1000], 5) + self.walk([3500, 1000], [5500, 1000], 5))
            + self.walk([5500, 1000], [9500, 1500], 8)
            + [[9500, 1500]] * 3
        )
        self.assertEqual(self.p.count("Schlafzimmer"), 0)
        self.assertEqual(self.p.count("Bad"), 1)
        self.assertEqual(self.p.count("Gang"), 0)

    def test_from_outside_and_back(self):
        self.run_path(self.walk([6000, 100], [6000, 1500], 4) + [[6000, 1500]] * 3)
        self.assertEqual(self.p.count("Gang"), 1)
        self.run_path(self.walk([6000, 1500], [6000, -200], 4))
        self.idle(3)
        self.assertEqual(self.p.count("Gang"), 0)

    def test_marked_exit_requires_inward_motion_and_only_confirms_once(self):
        self.p.doors[-1].exit = True
        self.p.counts["Gang"] = 1
        self.run_path([[6000, 100]] * 4)
        self.assertIsNone(self.p.last_homecoming)
        self.run_path([[6000, 320]])
        arrived = self.t
        self.assertEqual(self.p.last_homecoming, arrived)
        self.run_path([[6000, 700], [6000, 900]])
        self.assertEqual(self.p.last_homecoming, arrived)
        self.assertEqual(self.p.arrivals["Gang"], arrived)
        self.assertEqual(self.p.count("Gang"), 1)

    def test_no_homecoming_on_departure_or_turning_back_at_exit(self):
        self.p.doors[-1].exit = True
        self.run_path([[6000, y] for y in (650, 400, 200, 80, 450, 900)])
        self.assertIsNone(self.p.last_homecoming)
        self.assertNotIn("Gang", self.p.arrivals)

    def test_no_homecoming_after_lingering_at_exit(self):
        self.p.doors[-1].exit = True
        self.run_path([[6000, 100]] * 20 + [[6000, 600]])
        self.assertIsNone(self.p.last_homecoming)

    def test_unsensed_neighbour_is_not_a_homecoming(self):
        self.run_path(self.walk([6000, 100], [6000, 1500], 4))
        self.assertIn("Gang", self.p.arrivals)
        self.assertIsNone(self.p.last_homecoming)

    def test_two_visible_people_count_two_but_duplicates_one(self):
        self.run_path([[1000, 1000]] * 8, extra=[[3000, 3000]])
        self.assertEqual(self.p.count("Schlafzimmer"), 2)
        p = Presence(ROOMS, doors())
        for i in range(10):
            p.step(i * 0.5, [("oben", [1000, 1000]), ("oben", [1400, 1300])])
        self.assertEqual(p.count("Schlafzimmer"), 1)

    def test_approach_marks_target_room(self):
        self.run_path(self.walk([1500, 1000], [3500, 1000], 4))
        self.assertIn("Gang", self.p.approaching)

    def test_reset_and_hold_off(self):
        self.run_path([[1000, 3000]] * 4)
        self.p.reset("Schlafzimmer", self.t)
        self.assertEqual(self.p.count("Schlafzimmer"), 0)
        self.run_path([[1000, 3000]] * 4)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)
        self.t += 3
        self.p.step(self.t, [], hold={"Schlafzimmer"})
        self.assertEqual(self.p.count("Schlafzimmer"), 0)

    def test_observation_survives_evaluation_clock_offset(self):
        self.run_path([[1500, 2500]] * 4)
        self.assertTrue(self.p.observed("Schlafzimmer", self.t + 0.001))
        self.p.step(self.t + 0.5, [])
        self.assertFalse(self.p.observed("Schlafzimmer", self.t + 0.501))
        self.assertEqual(self.p.count("Schlafzimmer"), 1)

    def test_reasons_use_labels(self):
        self.p.configure(ROOMS, doors(), labels={"Schlafzimmer": "Bedroom", "Gang": "Hall"})
        self.run_path([[1500, 1000]] * 3 + self.walk([1500, 1000], [5500, 1000]) + [[5500, 1000]] * 3)
        assert self.p.reasons["Gang"] == {"code": "moved", "from": "Schlafzimmer", "to": "Gang"}
        assert self.p.reason("Gang") == {"code": "moved", "from": "Bedroom", "to": "Hall"}

    def test_leaving_through_door_is_no_approach_back(self):
        self.run_path(self.walk([1500, 1000], [5000, 1000], 8) + [[5000, 1000]] * 2)
        self.assertEqual(self.p.count("Gang"), 1)
        self.assertNotIn("Schlafzimmer", self.p.approaching)

    def test_long_near_door_dropout_does_not_add_people(self):
        for _ in range(5):
            self.run_path([[3700, 1000]] * 6)
            self.idle(60)
            self.assertEqual(self.p.count("Schlafzimmer"), 1)

    def test_unpaired_departure_reappears_on_same_side(self):
        for _ in range(4):
            self.run_path([[2000, 1000]] * 4 + self.walk([2000, 1000], [3700, 1000], 6))
            self.idle(4)
            self.run_path([[3700, 1000]] * 4)
            self.assertEqual(self.p.count("Schlafzimmer"), 1)
            self.assertEqual(len(self.p.deaths), 0)

    def test_expired_departure_reappears_after_a_minute(self):
        for _ in range(4):
            self.run_path([[2000, 1000]] * 4 + self.walk([2000, 1000], [3700, 1000], 6))
            self.idle(60)
            self.run_path([[3700, 1000]] * 4)
            self.assertEqual(self.p.count("Schlafzimmer"), 1)

    def test_two_simultaneous_people_at_door_are_still_counted(self):
        self.run_path([[3700, 1000]] * 10, extra=[[2500, 2500]])
        self.assertEqual(self.p.count("Schlafzimmer"), 2)

    def test_near_door_wall_crossing_does_not_release_room(self):
        self.run_path([[3700, 1900]] * 4 + self.walk([3700, 1900], [4600, 1900], 6) + [[4600, 1900]] * 5)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)
        self.assertEqual(self.p.count("Gang"), 0)

    def test_drop_inside_near_unseen_door_does_not_release_room(self):
        self.p.configure(ROOMS, doors(gang_covered=False))
        self.run_path(self.walk([1500, 1000], [3700, 1000], 6))
        self.idle(60)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)
        self.assertEqual(self.p.count("Gang"), 0)

    def test_drop_inside_near_unseen_door_expects_the_other_side(self):
        # Lost at the door: the hall may light up at once, the bedroom stays held.
        self.p.configure(ROOMS, doors(gang_covered=False))
        self.run_path(self.walk([1500, 1000], [3700, 1000], 6))
        self.idle(0.5)
        self.assertEqual(self.p.expected.get("Gang"), self.t)
        self.assertNotIn("Bad", self.p.expected)
        self.idle(60)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)
        self.assertEqual(self.p.count("Gang"), 0)

    def test_sitting_still_inside_expects_nothing(self):
        self.p.configure(ROOMS, doors(gang_covered=False))
        self.run_path([[1500, 1000]] * 6)
        self.idle(10)
        self.assertEqual(self.p.expected, {})

    def test_own_radar_seeing_through_doorway_moves_person_promptly(self):
        # The bedroom radar still reports the person 40 cm into the hall and
        # keeps calling it its own room; the measured crossing decides.
        self.p.configure(ROOMS, doors(gang_covered=False))
        path = self.walk([1500, 1000], [4400, 1000], 6)
        for point in path:
            self.t += 0.5
            self.p.step(self.t, [("oben", point, "Schlafzimmer")])
        self.t += 0.5
        self.p.step(self.t, [("oben", path[-1], "Schlafzimmer")])
        self.assertEqual(self.p.count("Gang"), 1)
        self.assertEqual(self.p.count("Schlafzimmer"), 0)

    def test_own_radar_near_wall_outside_door_keeps_room(self):
        # Beyond the outline but nowhere near the door: a wall, not a passage.
        self.p.configure(ROOMS, doors(gang_covered=False))
        for point in self.walk([3000, 3000], [4500, 3000], 6) + [[4500, 3000]] * 4:
            self.t += 0.5
            self.p.step(self.t, [("oben", point, "Schlafzimmer")])
        self.assertEqual(self.p.count("Schlafzimmer"), 1)
        self.assertEqual(self.p.count("Gang"), 0)

    def test_approach_seen_by_radar_ahead_expects_that_room(self):
        # Walking along the hall to the bathroom door; the bathroom radar sees
        # through its door and reports the person: that room lights fully.
        for point in self.walk([5000, 1000], [7400, 1000], 6):
            self.t += 0.5
            self.p.step(self.t, [("oben", point, None, "Bad")])
        self.assertEqual(self.p.expected.get("Bad"), self.t)
        self.assertEqual(self.p.count("Bad"), 0)

    def test_approach_seen_only_by_own_radar_just_pre_lights(self):
        for point in self.walk([5000, 1000], [7400, 1000], 6):
            self.t += 0.5
            self.p.step(self.t, [("oben", point, None, "Gang")])
        self.assertEqual(self.p.approaching.get("Bad"), self.t)
        self.assertNotIn("Bad", self.p.expected)

    def test_jitter_across_door_outline_does_not_release_room(self):
        self.run_path([[3500, 1000]] * 4 + [[4100, 1000], [3900, 1000]] * 8)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)
        self.assertEqual(self.p.count("Gang"), 0)


# Labor mit Deckenradar, das auch den tiefer liegenden Balkon sieht (Nebenzone
# ohne eigene Kontur), Büro nebenan. Rundgang vom 27.10.2026.
LABOR = {
    "Labor": {"floor": "unten", "polygon": [[0, 0], [4000, 0], [4000, 5000], [0, 5000]]},
    "Balkon": {"floor": "unten", "polygon": None},
    "Büro": {"floor": "unten", "polygon": [[4000, 0], [8000, 0], [8000, 4000], [4000, 4000]]},
}


class SubAreaTests(unittest.TestCase):
    def setUp(self):
        self.p = Presence(
            LABOR,
            [Door("Labor", "Büro", "unten", [4000, 1000]), Door("Labor", "Balkon", "unten", None, True)],
        )
        self.p.max_people = 2
        self.t = 0.0

    def walk(self, points, room=None):
        for point in points:
            self.t += 0.5
            self.p.step(self.t, [("unten", point, room)] if point else [])

    def idle(self, seconds):
        self.walk([None] * int(seconds / 0.5))

    def test_reappearing_in_sub_area_is_the_same_person(self):
        self.walk([[3500, 1000], [3000, 1500], [2500, 2000], [2000, 2500], [1500, 3000], [800, 3100], [100, 3150]])
        # Der Balkon liegt hinter der Laborkontur; dort verschwindet das Ziel.
        self.walk([[-800, 3200]], "Balkon")
        self.idle(240)
        self.assertEqual(self.p.counts.get("Labor"), 1)
        self.walk([[-750, 3000], [-700, 2900], [-650, 2800], [-600, 2700]], "Balkon")
        self.assertEqual((self.p.count("Balkon"), self.p.count("Labor")), (1, 0))
        self.walk([[300, 2400], [1200, 1900], [2200, 1400], [3200, 1100], [3900, 1000]])
        self.assertEqual((self.p.count("Balkon"), self.p.count("Labor")), (0, 1))
        self.walk([[4200, 1000], [4600, 1000], [5000, 1000], [5400, 1000]])
        self.idle(5)
        self.assertEqual({r: self.p.count(r) for r in LABOR}, {"Labor": 0, "Balkon": 0, "Büro": 1})

    def test_somebody_else_on_the_balcony_keeps_the_room(self):
        self.walk([[3500, 1000], [3000, 1500], [2500, 2000], [2000, 2500]])
        self.idle(60)  # sitting still in the middle of the lab
        self.walk([[-900, 4600], [-850, 4500], [-800, 4400], [-750, 4300]], "Balkon")
        self.assertEqual((self.p.count("Balkon"), self.p.count("Labor")), (1, 1))


class HouseholdTests(PresenceTests):
    """Haushalt von bis zu zwei Personen."""

    def setUp(self):
        super().setUp()
        self.p.max_people = 2

    def test_standing_echo_elsewhere_keeps_the_room(self):
        self.run_path([[1000, 3000]] * 4)
        self.idle(120)
        self.run_path([[10000, 2000]] * 20)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)

    def test_one_person_seen_by_two_radars_is_one(self):
        # Gangradar sieht die Person im Gang, das Schlafzimmerradar durch die
        # Tür knapp außerhalb seines Raums (eigener Raum bis 800 mm erzwungen).
        for i in range(10):
            self.t += 0.5
            self.p.step(
                self.t, [("oben", [4600, 1100], "Gang", "Gang"), ("oben", [4500, 900], "Schlafzimmer", "Schlafzimmer")]
            )
        self.assertEqual(self.p.count("Gang"), 1)
        self.assertEqual(self.p.count("Schlafzimmer"), 0)

    def test_new_target_at_door_of_empty_room_lights_at_once(self):
        self.t += 0.5
        self.p.step(self.t, [("oben", [8400, 1000], "Bad", "Bad")])
        self.assertEqual(self.p.expected.get("Bad"), self.t)
        self.assertEqual(self.p.count("Bad"), 0, "Gezählt wird erst nach der Bestätigung.")

    def test_shifting_on_a_chair_near_the_door_pre_lights_once(self):
        lit = 0
        for _ in range(5):
            for point in [[6800, 1000], [7300, 1000], [7500, 1000], [7500, 1000], [6800, 1000], [6800, 1000]]:
                self.t += 0.5
                before = self.p.approaching.get("Bad")
                self.p.step(self.t, [("oben", point, None, "Gang")])
                if (
                    self.p.approaching.get("Bad") != before
                    and before is None
                    or (before is not None and self.p.approaching.get("Bad") - before > 2)
                ):
                    lit += 1
        self.assertEqual(lit, 1)


class SubAreaShadowTests(SubAreaTests):
    def test_lab_radar_mirroring_somebody_in_the_office_is_no_balcony(self):
        for _ in range(10):
            self.t += 0.5
            self.p.step(self.t, [("unten", [5000, 1500], "Büro", "Büro"), ("unten", [-800, 3200], "Balkon", "Labor")])
        self.assertEqual(self.p.count("Balkon"), 0)
        self.assertEqual(self.p.count("Büro"), 1)

    def test_balcony_while_office_is_empty_counts(self):
        for _ in range(10):
            self.t += 0.5
            self.p.step(self.t, [("unten", [-800, 3200], "Balkon", "Labor")])
        self.assertEqual(self.p.count("Balkon"), 1)


class PathTests(PresenceTests):
    def test_seen_arriving_next_door_before_the_radar_lets_go(self):
        # Das Schlafzimmerradar folgt der Person in den Gang (Grenze neben dem
        # Türpunkt überquert) und hält ihre letzte Position noch, während das
        # Badradar sie schon an seiner Tür sieht.
        own = [
            ("oben", p, "Schlafzimmer", "Schlafzimmer")
            for p in [[1500, 1800]] * 3 + self.walk([1500, 1800], [4300, 1800], 6)
        ]
        for obs in own:
            self.t += 0.5
            self.p.step(self.t, [obs])
        self.assertEqual(self.p.count("Schlafzimmer"), 1)
        for point in self.walk([8300, 1000], [9500, 1500], 6):
            self.t += 0.5
            self.p.step(self.t, [("oben", point, "Bad", "Bad"), ("oben", [4300, 1800], "Schlafzimmer", "Schlafzimmer")])
        self.idle(5)
        self.assertEqual(self.p.count("Bad"), 1)
        self.assertEqual(self.p.count("Schlafzimmer"), 0)
        self.assertIn("Gang", self.p.passages)
        self.assertEqual(self.p.count("Gang"), 0)

    def test_lost_beyond_the_outline_without_anybody_next_door_holds(self):
        own = [
            ("oben", p, "Schlafzimmer", "Schlafzimmer")
            for p in [[1500, 1800]] * 3 + self.walk([1500, 1800], [4300, 1800], 6)
        ]
        for obs in own:
            self.t += 0.5
            self.p.step(self.t, [obs])
        self.idle(30)
        self.assertEqual(self.p.count("Schlafzimmer"), 1)


# Zwei Roboterkarten: unten Büro, oben der Gang mit Treppe, der unten am Büro
# weitergeht. Die Bürotür liegt auf beiden Karten, die Wohnungstür im Gang.
#   unten: Büro 0..3000 x 0..4000, Tür bei (1500, 4000)
#   oben:  Gang 0..1500 x 0..8000, Bürotür bei (750, 7000), Wohnungstür bei (0, 5500)
FLOORS = {
    "Büro": {"floor": "unten", "polygon": [[0, 0], [3000, 0], [3000, 4000], [0, 4000]]},
    "Gang": {"floor": "oben", "polygon": [[0, 0], [1500, 0], [1500, 8000], [0, 8000]]},
}


class FloorLinkTests(unittest.TestCase):
    def setUp(self):
        self.p = Presence(
            FLOORS,
            [
                Door("Büro", "Gang", "unten", [1500, 4000], {"Büro": True, "Gang": True}, ("oben", [750, 7000])),
                Door("Gang", OUTSIDE, "oben", [0, 5500], False),
            ],
        )
        self.t = 0.0

    def step(self, *obs):
        self.t += 0.5
        self.p.step(self.t, list(obs))

    def office(self, point):
        return ("unten", point, "Büro", "Büro")

    def hall(self, point):
        return ("oben", point, "Gang", "Gang")

    def walk(self, start, end, steps=6):
        return PresenceTests.walk(None, start, end, steps)

    def idle(self, seconds, *obs):
        for _ in range(int(seconds / 0.5)):
            self.step(*obs)

    def sit_in_office(self):
        for _ in range(4):
            self.step(self.office([1500, 2000]))
        self.assertEqual(self.p.count("Büro"), 1)

    def test_out_of_the_office_into_the_hall_of_the_other_map(self):
        self.sit_in_office()
        for point in self.walk([1500, 2000], [1500, 3800]):
            self.step(self.office(point))
        for point in self.walk([750, 6900], [750, 5000]):
            self.step(self.hall(point))
        self.idle(4, self.hall([750, 5000]))
        self.assertEqual((self.p.count("Büro"), self.p.count("Gang")), (0, 1))

    def test_office_radar_seeing_into_the_hall_counts_nobody_twice(self):
        # Das Büroradar sieht durch die Tür in den unteren Gang, während das
        # Gangradar dieselbe Person schon sieht.
        self.sit_in_office()
        for point in self.walk([1500, 2000], [1500, 3900]):
            self.step(self.office(point))
        for a, b in zip(self.walk([1500, 4000], [1600, 4800]), self.walk([750, 6900], [750, 6000])):
            self.step(self.office(a), self.hall(b))
        for point in self.walk([750, 6000], [750, 4000]):
            self.step(self.hall(point))
        self.idle(4, self.hall([750, 4000]))
        self.assertEqual((self.p.count("Büro"), self.p.count("Gang")), (0, 1))

    def test_standing_at_the_front_door_and_vanishing_is_leaving(self):
        for point in [[750, 2000]] * 4 + self.walk([750, 2000], [-30, 5450], 8):
            self.step(self.hall(point))
        # In der Türöffnung: das Radar hält die letzte Position, dann ist sie weg.
        self.idle(8, self.hall([-30, 5450]))
        self.idle(4)
        self.assertEqual(self.p.count("Gang"), 0)
        self.assertEqual(self.p.reason("Gang")["code"], "went_out")


class EchoTests(PresenceTests):
    def test_held_coordinates_after_leaving_are_nobody_new(self):
        self.run_path([[6000, 1000]] * 4 + self.walk([6000, 1000], [7600, 1000], 4))
        self.assertEqual(self.p.count("Gang"), 1)
        # Bad sieht sie an seiner Tür, das Gangradar hält noch ihre letzte Stelle.
        for point in self.walk([8300, 1000], [9500, 1500], 6):
            self.t += 0.5
            self.p.step(self.t, [("oben", point, "Bad", "Bad"), ("oben", [7600, 1000], "Gang", "Gang")])
        self.idle(5)
        self.assertEqual((self.p.count("Gang"), self.p.count("Bad")), (0, 1))

    def test_lingering_at_the_door_and_turning_up_behind_it_moves(self):
        self.run_path([[6000, 1000]] * 4 + self.walk([6000, 1000], [4600, 1200], 4) + [[4600, 1200]] * 2)
        # Steht an der Tür, wird drinnen schon gesehen, dann lässt das Gangradar los.
        for point in self.walk([3500, 1100], [2000, 1500], 6):
            self.t += 0.5
            self.p.step(self.t, [("oben", point, "Schlafzimmer", "Schlafzimmer")])
        self.idle(4, extra=[[2000, 1500]])
        self.assertEqual((self.p.count("Gang"), self.p.count("Schlafzimmer")), (0, 1))


class BesideTheDoorTests(PresenceTests):
    """Labor und Büro, 27.10.2026: Schreibtisch 1,2–1,9 m vor der Tür,
    Deckenradar im Nebenraum mit Spiegelbildern jenseits der Wand."""

    def bad(self, point):
        return ("oben", point, "Bad", "Bad")

    def gang(self, point):
        return ("oben", point, "Gang", "Gang")

    def leave_bad_to_door(self):
        for point in [[10000, 1000]] * 4 + self.walk([10000, 1000], [8300, 1000], 4):
            self.t += 0.5
            self.p.step(self.t, [self.bad(point)])
        self.assertEqual(self.p.count("Bad"), 1)

    def test_vanishing_at_the_door_and_appearing_at_a_desk_beside_it_moves(self):
        self.leave_bad_to_door()
        self.idle(3)
        # Das Gangradar sieht die Tür spät: erst am Schreibtisch, 1,7 m entfernt.
        for _ in range(8):
            self.t += 0.5
            self.p.step(self.t, [self.gang([6400, 1500])])
        self.assertEqual((self.p.count("Bad"), self.p.count("Gang")), (0, 1))

    def test_held_coordinates_do_not_use_up_the_pairing_window(self):
        self.leave_bad_to_door()
        # Am Schreibtisch schon gesehen, während das Badradar die Türstelle 6 s hält.
        for _ in range(12):
            self.t += 0.5
            self.p.step(self.t, [self.bad([8300, 1000]), self.gang([6400, 1500])])
        for _ in range(10):
            self.t += 0.5
            self.p.step(self.t, [self.gang([6400, 1500])])
        self.assertEqual((self.p.count("Bad"), self.p.count("Gang")), (0, 1))

    def test_followed_through_the_door_to_somebody_seen_there_is_gone(self):
        sitting = [5000, 1500]
        for _ in range(8):
            self.t += 0.5
            self.p.step(self.t, [self.gang(sitting)])
        self.leave_bad_to_door()
        # Das Badradar folgt durch die Tür, zuletzt neben beide Umrisse gehalten.
        for point in [[7850, 1000], [7900, 2300], [7900, 2300]]:
            self.t += 0.5
            self.p.step(self.t, [self.bad(point), self.gang(sitting)])
        self.idle(4, extra=[sitting])
        self.assertEqual((self.p.count("Bad"), self.p.count("Gang")), (0, 1))

    def test_target_behind_a_wall_shows_nobody(self):
        # Spiegelbild 30 cm hinter der Außenwand, weit weg von jeder Tür.
        for _ in range(20):
            self.t += 0.5
            self.p.step(self.t, [("oben", [-300, 2500], "Schlafzimmer", "Schlafzimmer")])
        self.assertEqual(self.p.count("Schlafzimmer"), 0)

    def test_target_seen_through_the_door_in_the_next_room_shows_nobody(self):
        for _ in range(20):
            self.t += 0.5
            self.p.step(self.t, [("oben", [4600, 1500], "Schlafzimmer", "Schlafzimmer")])
        self.assertEqual(self.p.count("Schlafzimmer"), 0)

    def test_just_outside_the_outline_at_the_door_counts_behind_the_wall_not(self):
        for _ in range(20):
            self.t += 0.5
            self.p.step(
                self.t,
                [
                    ("oben", [3800, 1000], "Schlafzimmer", "Schlafzimmer"),
                    ("oben", [3950, 4200], "Schlafzimmer", "Schlafzimmer"),
                ],
            )
        self.assertEqual(self.p.count("Schlafzimmer"), 1)
