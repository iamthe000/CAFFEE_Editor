"""隠しミニゲーム :tetris の盤面ロジック。

描画とキー入力は Editor 本体側。ここは盤面・スコア計算のみ。
"""
import random


TETRIS_WIDTH = 10


TETRIS_HEIGHT = 20


TETRIS_SHAPES = {
    "I": [(-1, 0), (0, 0), (1, 0), (2, 0)],
    "O": [(0, 0), (1, 0), (0, 1), (1, 1)],
    "T": [(-1, 0), (0, 0), (1, 0), (0, 1)],
    "S": [(0, 0), (1, 0), (-1, 1), (0, 1)],
    "Z": [(-1, 0), (0, 0), (0, 1), (1, 1)],
    "J": [(-1, 0), (0, 0), (1, 0), (-1, 1)],
    "L": [(-1, 0), (0, 0), (1, 0), (1, 1)],
}


TETRIS_PIECE_IDS = {name: i + 1 for i, name in enumerate(
    ("I", "O", "T", "S", "Z", "J", "L"))}


TETRIS_LINE_SCORES = (0, 100, 300, 500, 800)


def tetris_drop_interval(level):
    """レベルに応じた落下間隔 (秒)。レベルが上がるほど速くなる。"""
    return max(0.05, 0.8 * (0.85 ** (max(1, level) - 1)))


class TetrisGame:
    """テトリスの状態遷移だけを持つクラス (curses 非依存)。

    board は TETRIS_HEIGHT 行 x TETRIS_WIDTH 列で、0=空、1..7=ピースID。
    落下中ピースは board に含めず、current_cells() で重ねて描画する。
    """

    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.reset()

    def reset(self):
        self.board = [[0] * TETRIS_WIDTH for _ in range(TETRIS_HEIGHT)]
        self.score = 0
        self.lines = 0
        self.game_over = False
        self._bag = []
        self.next_piece = self._draw_piece()
        self._spawn()

    @property
    def level(self):
        return self.lines // 10 + 1

    def _draw_piece(self):
        # 7種を1巡するバッグ方式 (偏りを抑える)
        if not self._bag:
            self._bag = list(TETRIS_SHAPES)
            self.rng.shuffle(self._bag)
        return self._bag.pop()

    def _spawn(self):
        self.piece = self.next_piece
        self.next_piece = self._draw_piece()
        self.cells = list(TETRIS_SHAPES[self.piece])
        self.x = TETRIS_WIDTH // 2 - 1
        self.y = 0
        if self._collides(self.cells, self.x, self.y):
            self.game_over = True

    def _collides(self, cells, x, y):
        for dx, dy in cells:
            bx, by = x + dx, y + dy
            if bx < 0 or bx >= TETRIS_WIDTH or by >= TETRIS_HEIGHT:
                return True
            if by >= 0 and self.board[by][bx]:
                return True
        return False

    def current_cells(self):
        """落下中ピースの絶対座標 [(x, y), ...]。"""
        return [(self.x + dx, self.y + dy) for dx, dy in self.cells]

    def ghost_cells(self):
        """ハードドロップした場合の着地位置 [(x, y), ...]。"""
        y = self.y
        while not self._collides(self.cells, self.x, y + 1):
            y += 1
        return [(self.x + dx, y + dy) for dx, dy in self.cells]

    def move(self, dx):
        if self.game_over:
            return False
        if self._collides(self.cells, self.x + dx, self.y):
            return False
        self.x += dx
        return True

    def rotate(self):
        if self.game_over or self.piece == "O":
            return False
        # y軸下向き画面での時計回り: (x, y) -> (-y, x)
        rotated = [(-dy, dx) for dx, dy in self.cells]
        # 簡易ウォールキック: その場 → 左右1 → 左右2 の順に試す。
        # 出現直後 (y=0) の回転で上端が盤面の外 (y=-1) に出て
        # 見えなくなる場合は、下へ1段ずらして盤面内に収める。
        for kick_x, kick_y in ((0, 0), (-1, 0), (1, 0), (-2, 0),
                               (2, 0), (0, 1), (-1, 1), (1, 1)):
            new_x, new_y = self.x + kick_x, self.y + kick_y
            if any(new_y + dy < 0 for _dx, dy in rotated):
                continue
            if not self._collides(rotated, new_x, new_y):
                self.cells = rotated
                self.x, self.y = new_x, new_y
                return True
        return False

    def soft_drop(self):
        """1段落とす。着地したら固定して True を返す。"""
        if self.game_over:
            return False
        if self._collides(self.cells, self.x, self.y + 1):
            self._lock()
            return True
        self.y += 1
        self.score += 1
        return False

    def hard_drop(self):
        if self.game_over:
            return
        distance = 0
        while not self._collides(self.cells, self.x, self.y + 1):
            self.y += 1
            distance += 1
        self.score += distance * 2
        self._lock()

    def tick(self):
        """重力で1段落とす (ソフトドロップと違いスコアは付かない)。"""
        if self.game_over:
            return
        if self._collides(self.cells, self.x, self.y + 1):
            self._lock()
        else:
            self.y += 1

    def _lock(self):
        piece_id = TETRIS_PIECE_IDS[self.piece]
        cells = self.current_cells()
        if any(by < 0 for _bx, by in cells):
            # 高く積み上がって盤面外で固定される場合はゲームオーバー。
            # 部分ピースだけ盤面に残さないよう、1マスも書かない。
            self.game_over = True
            return
        for bx, by in cells:
            self.board[by][bx] = piece_id
        self._clear_lines()
        if not self.game_over:
            self._spawn()

    def _clear_lines(self):
        kept = [row for row in self.board if not all(row)]
        cleared = TETRIS_HEIGHT - len(kept)
        if cleared:
            self.score += TETRIS_LINE_SCORES[cleared] * self.level
            self.lines += cleared
            self.board = ([[0] * TETRIS_WIDTH for _ in range(cleared)]
                          + kept)
        return cleared


