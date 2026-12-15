import math
import unittest

from engine.geometry import (
    angle_diff,
    angle_lerp,
    circle_rect_overlap,
    clamp,
    segment_circle_t,
    segment_rect_t,
    v_dist,
    v_norm,
)


class VectorTests(unittest.TestCase):
    def test_distance_and_normalize(self):
        self.assertAlmostEqual(v_dist((0, 0), (3, 4)), 5.0)
        self.assertEqual(v_norm((0, 0)), (0.0, 0.0))
        self.assertAlmostEqual(v_norm((3, 4))[0], 0.6)
        self.assertAlmostEqual(v_norm((3, 4))[1], 0.8)

    def test_clamp(self):
        self.assertEqual(clamp(-5, 0, 10), 0)
        self.assertEqual(clamp(5, 0, 10), 5)
        self.assertEqual(clamp(50, 0, 10), 10)

    def test_angle_diff_wraps(self):
        self.assertAlmostEqual(angle_diff(0.1, 2 * math.pi - 0.1), 0.2, places=5)
        self.assertAlmostEqual(angle_diff(math.pi, -math.pi), 0.0, places=5)

    def test_angle_lerp(self):
        self.assertAlmostEqual(angle_lerp(0.0, 1.0, 0.5), 0.5)
        self.assertAlmostEqual(angle_lerp(3.0, -3.0, 0.5), math.pi)


class SegmentRectTests(unittest.TestCase):
    rect = (10.0, 10.0, 20.0, 20.0)

    def test_crossing(self):
        result = segment_rect_t((0, 20), (40, 20), self.rect)
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result[0], 0.25)
        self.assertAlmostEqual(result[1], 0.75)

    def test_miss(self):
        self.assertIsNone(segment_rect_t((0, 0), (40, 0), self.rect))
        self.assertIsNone(segment_rect_t((0, 50), (40, 50), self.rect))

    def test_inside(self):
        result = segment_rect_t((15, 15), (20, 20), self.rect)
        self.assertIsNotNone(result)
        self.assertEqual(result, (0.0, 1.0))

    def test_touching_border(self):
        self.assertIsNotNone(segment_rect_t((5, 10), (15, 10), self.rect))


class SegmentCircleTests(unittest.TestCase):
    def test_hit(self):
        t = segment_circle_t((0, 0), (100, 0), (50, 0), 10)
        self.assertIsNotNone(t)
        self.assertAlmostEqual(t, 0.4)

    def test_miss(self):
        self.assertIsNone(segment_circle_t((0, 0), (100, 0), (50, 40), 10))

    def test_start_inside(self):
        self.assertEqual(segment_circle_t((50, 0), (100, 0), (50, 0), 10), 0.0)

    def test_zero_length(self):
        self.assertEqual(segment_circle_t((5, 5), (5, 5), (5, 5), 2), 0.0)
        self.assertIsNone(segment_circle_t((50, 50), (50, 50), (5, 5), 2))


class CircleRectTests(unittest.TestCase):
    def test_overlap(self):
        self.assertTrue(circle_rect_overlap((5, 5), 3, (0, 0, 10, 10)))
        self.assertTrue(circle_rect_overlap((12, 5), 3, (0, 0, 10, 10)))
        self.assertFalse(circle_rect_overlap((20, 20), 3, (0, 0, 10, 10)))


if __name__ == "__main__":
    unittest.main()
