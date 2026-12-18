"""テトリスの上端回転・固定の回帰テスト。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from caffee_tetris import TETRIS_SHAPES, TetrisGame


class TestTetrisEdges(unittest.TestCase):
    def test_rotate_at_spawn_stays_visible(self):
        game = TetrisGame()
        game.board = [[0] * 10 for _ in range(20)]
        game.piece = "I"
        game.cells = list(TETRIS_SHAPES["I"])
        game.x, game.y = 4, 0
        game.game_over = False
        self.assertTrue(game.rotate())
        self.assertTrue(all(y >= 0 for _x, y in game.current_cells()))

    def test_lock_above_board_leaves_no_partial_piece(self):
        game = TetrisGame()
        game.board = [[0] * 10 for _ in range(20)]
        game.piece = "I"
        # 回転を重ねた形では正の y のセルが先に来る
        game.cells = [(0, 1), (0, 0), (0, -1), (0, -2)]
        game.x, game.y = 4, 0
        game.game_over = False
        game._lock()
        self.assertTrue(game.game_over)
        self.assertFalse(any(any(row) for row in game.board))



if __name__ == "__main__":
    unittest.main()
