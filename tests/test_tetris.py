"""隠しミニゲーム :tetris の純粋ロジック (TetrisGame) のテスト。"""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from caffee_features import (
    TETRIS_HEIGHT,
    TETRIS_PIECE_IDS,
    TETRIS_SHAPES,
    TETRIS_WIDTH,
    TetrisGame,
    tetris_drop_interval,
)


def make_game(seed=0):
    return TetrisGame(random.Random(seed))


class TestTetrisGame(unittest.TestCase):
    def test_spawn_inside_board(self):
        game = make_game()
        self.assertIn(game.piece, TETRIS_SHAPES)
        self.assertIn(game.next_piece, TETRIS_SHAPES)
        for x, y in game.current_cells():
            self.assertTrue(0 <= x < TETRIS_WIDTH)
            self.assertTrue(0 <= y < TETRIS_HEIGHT)
        self.assertFalse(game.game_over)

    def test_seven_bag_contains_all_pieces(self):
        game = make_game(42)
        seen = [game.piece, game.next_piece]
        for _ in range(5):
            seen.append(game._draw_piece())
        self.assertEqual(sorted(seen), sorted(TETRIS_SHAPES))

    def test_move_and_wall_collision(self):
        game = make_game()
        start_x = game.x
        self.assertTrue(game.move(-1))
        self.assertEqual(game.x, start_x - 1)
        for _ in range(TETRIS_WIDTH):
            game.move(-1)
        leftmost = min(x for x, _ in game.current_cells())
        self.assertEqual(leftmost, 0)
        self.assertFalse(game.move(-1))

    def test_rotate_changes_cells_and_o_piece_is_stable(self):
        game = make_game()
        game.piece = "T"
        game.cells = list(TETRIS_SHAPES["T"])
        before = list(game.cells)
        self.assertTrue(game.rotate())
        self.assertNotEqual(game.cells, before)
        game.piece = "O"
        game.cells = list(TETRIS_SHAPES["O"])
        self.assertFalse(game.rotate())

    def test_hard_drop_locks_piece_and_scores(self):
        game = make_game()
        piece_id = TETRIS_PIECE_IDS[game.piece]
        game.hard_drop()
        locked = sum(row.count(piece_id) for row in game.board)
        self.assertEqual(locked, 4)
        self.assertGreater(game.score, 0)

    def test_soft_drop_scores_and_locks_at_bottom(self):
        game = make_game()
        score_before = game.score
        locked = False
        for _ in range(TETRIS_HEIGHT + 2):
            if game.soft_drop():
                locked = True
                break
        self.assertTrue(locked)
        self.assertGreater(game.score, score_before)

    def test_line_clear_and_score(self):
        game = make_game()
        # 最下段を1マス空けて埋め、Iピースを横向きに落として消す
        game.board[TETRIS_HEIGHT - 1] = [1] * 6 + [0] * 4
        game.piece = "I"
        game.cells = list(TETRIS_SHAPES["I"])
        game.x = 7
        game.y = 0
        game.hard_drop()
        self.assertEqual(game.lines, 1)
        self.assertGreaterEqual(game.score, 100)
        self.assertTrue(all(cell == 0
                            for cell in game.board[TETRIS_HEIGHT - 1]))

    def test_level_rises_with_lines(self):
        game = make_game()
        self.assertEqual(game.level, 1)
        game.lines = 10
        self.assertEqual(game.level, 2)
        self.assertLess(tetris_drop_interval(2), tetris_drop_interval(1))
        self.assertGreaterEqual(tetris_drop_interval(99), 0.05)

    def test_game_over_when_stack_reaches_top(self):
        game = make_game()
        for y in range(TETRIS_HEIGHT):
            game.board[y] = [1] * TETRIS_WIDTH
        game._spawn()
        self.assertTrue(game.game_over)
        # ゲームオーバー後は操作を受け付けない
        self.assertFalse(game.move(-1))
        game.hard_drop()
        game.tick()

    def test_ghost_cells_are_below_current(self):
        game = make_game()
        ghost = game.ghost_cells()
        current = game.current_cells()
        self.assertEqual([x for x, _ in ghost], [x for x, _ in current])
        self.assertTrue(all(gy >= cy for (_, gy), (_, cy)
                            in zip(ghost, current)))
        self.assertEqual(max(y for _, y in ghost), TETRIS_HEIGHT - 1)

    def test_reset_restores_initial_state(self):
        game = make_game()
        game.hard_drop()
        game.reset()
        self.assertEqual(game.score, 0)
        self.assertEqual(game.lines, 0)
        self.assertFalse(game.game_over)
        self.assertTrue(all(cell == 0 for row in game.board for cell in row))

    def test_tick_locks_at_bottom_without_score(self):
        game = make_game()
        piece = game.piece
        for _ in range(TETRIS_HEIGHT + 2):
            game.tick()
            if game.piece != piece:
                break
        self.assertEqual(game.score, 0)
        locked = sum(sum(1 for cell in row if cell) for row in game.board)
        self.assertEqual(locked, 4)


if __name__ == "__main__":
    unittest.main()
