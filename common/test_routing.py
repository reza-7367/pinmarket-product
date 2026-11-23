import dataclasses

from django.test import SimpleTestCase, tag

from common.geo import haversine_km
from common.routing import (
    RouteResult, RoutingError, RoutingProvider, RoutingUnavailable, StraightLineProvider,
)

TEHRAN, ISFAHAN = (35.6892, 51.3890), (32.6546, 51.6680)


@tag('geo')
class StraightLineProviderTests(SimpleTestCase):
    def test_distance_equals_haversine_used_for_delivery_fee(self):
        r = StraightLineProvider().route(TEHRAN, ISFAHAN)
        self.assertEqual(r.distance_km, haversine_km(*TEHRAN, *ISFAHAN))
        self.assertIsNone(r.duration_min)
        self.assertEqual(r.source, 'straight_line')

    def test_same_point_is_zero(self):
        self.assertEqual(StraightLineProvider().route(TEHRAN, TEHRAN).distance_km, 0)

    def test_rejects_points_outside_iran_or_non_finite(self):
        p = StraightLineProvider()
        for bad in ((48.85, 2.35), (float('nan'), 51.0), (35.0, float('inf'))):
            with self.assertRaises(ValueError):
                p.route(bad, TEHRAN)
            with self.assertRaises(ValueError):
                p.route(TEHRAN, bad)

    def test_result_is_immutable(self):
        r = StraightLineProvider().route(TEHRAN, ISFAHAN)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            r.distance_km = 1

    def test_contract_a_road_provider_can_implement(self):
        class FakeRoad:
            name = 'fake'
            def route(self, origin, destination):
                raise RoutingUnavailable('down')

        provider: RoutingProvider = FakeRoad()
        with self.assertRaises(RoutingError):        # Unavailable زیرکلاس RoutingError است
            provider.route(TEHRAN, ISFAHAN)
        self.assertIsInstance(RouteResult(1.0, 2.0, 'fake'), RouteResult)
