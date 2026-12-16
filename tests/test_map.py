import unittest
from collections import deque

from engine import config
from engine.map import COLS, ROWS, TILE, GameMap


class MapStructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.map = GameMap()

    def test_dimensions(self):
        self.assertEqual(self.map.width, COLS * TILE)
        self.assertEqual(self.map.height, ROWS * TILE)
        self.assertEqual(self.map.tile_size, TILE)
        self.assertEqual(len(self.map.tiles), ROWS)
        self.assertEqual(len(self.map.tiles[0]), COLS)

    def test_wall_types(self):
        self.assertTrue(any(w.penetrable for w in self.map.walls))
        self.assertTrue(any(not w.penetrable for w in self.map.walls))

    def test_all_walkable_tiles_connected(self):
        empty = [(r, c) for r in range(ROWS) for c in range(COLS)
                 if self.map.tiles[r][c] == 0]
        self.assertGreater(len(empty), 300)
        start = empty[0]
        seen = {start}
        queue = deque([start])
        while queue:
            r, c = queue.popleft()
            for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                cell = (r + dr, c + dc)
                if cell in seen:
                    continue
                rr, cc = cell
                if 0 <= rr < ROWS and 0 <= cc < COLS and self.map.tiles[rr][cc] == 0:
                    seen.add(cell)
                    queue.append(cell)
        self.assertEqual(len(seen), len(empty))

    def test_spawns_walkable(self):
        for side in (config.ATTACK, config.DEFENSE):
            spawns = self.map.spawns_for(side)
            self.assertGreaterEqual(len(spawns), config.MAX_TEAM_SIZE)
            for point in spawns:
                self.assertTrue(self.map.walkable_circle(*point), point)

    def test_sites_walkable(self):
        self.assertEqual({site.name for site in self.map.sites}, {"A", "B"})
        for site in self.map.sites:
            self.assertTrue(self.map.walkable_circle(*site.pos))
            self.assertIs(self.map.site_at(site.pos), site)

    def test_walkable_circle_blocks_walls(self):
        self.assertFalse(self.map.walkable_circle(16, 16))
        self.assertFalse(self.map.walkable_circle(-10, 400))
        self.assertTrue(self.map.walkable_circle(1040, 144))

    def test_nav_grid_matches_tiles(self):
        nav = self.map.nav_grid()
        for r in range(ROWS):
            for c in range(COLS):
                self.assertEqual(nav[r][c], 1 if self.map.tiles[r][c] == 0 else 0)


class LineOfSightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.map = GameMap()

    def test_clear_in_open_room(self):
        self.assertTrue(self.map.los_clear((1008, 144), (1072, 144)))

    def test_reverse_direction_inside_tile_does_not_visit_adjacent_wall(self):
        for start, end in (((210.85, 163.83), (208, 176)),
                           ((176, 210), (176, 208))):
            with self.subTest(start=start, end=end):
                self.assertTrue(self.map.los_clear(start, end))
                self.assertTrue(self.map.los_clear(end, start))

    def test_blocked_by_wall(self):
        self.assertFalse(self.map.los_clear((1008, 144), (752, 400)))

    def test_penetrable_blocks_vision(self):
        # Деревянный забор в центре: прострел возможен, обзор — нет.
        self.assertEqual(self.map.tile_at(700, 400), 2)
        self.assertFalse(self.map.los_clear((624, 400), (752, 400)))
        self.assertFalse(self.map.los_clear((752, 400), (624, 400)))

    def test_ray_hits_reports_penetrable(self):
        hits = self.map.ray_hits((624, 400), (752, 400))
        self.assertTrue(hits)
        self.assertTrue(any(wall.penetrable for _, wall in hits))
        self.assertFalse(any(not wall.penetrable for _, wall in hits))

    def test_ray_hits_reports_solid(self):
        hits = self.map.ray_hits((368, 368), (464, 368))
        self.assertTrue(hits)
        first_t, first_wall = hits[0]
        self.assertFalse(first_wall.penetrable)
        self.assertLess(first_t, 1.0)

    def test_smoke_blocks_vision(self):
        from engine.map import Smoke

        smoke = Smoke(x=1040, y=144, radius=85, until=100.0)
        self.assertFalse(self.map.los_clear((1008, 144), (1072, 144), [smoke]))
        # Дым в стороне не мешает.
        far = Smoke(x=200, y=600, radius=85, until=100.0)
        self.assertTrue(self.map.los_clear((1008, 144), (1072, 144), [far]))


if __name__ == "__main__":
    unittest.main()
