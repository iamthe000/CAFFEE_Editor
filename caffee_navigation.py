"""ブックマークとジャンプ履歴。

位置は (filename, y, x) のタプル。filename が None のタブは
タブ自体を指せないので、呼び出し側で id(tab) 等を渡す。
"""

JUMP_HISTORY_LIMIT = 100


class JumpHistory:
    """戻る/進む履歴。現在位置を指す index を持つブラウザ型。"""

    def __init__(self, limit=JUMP_HISTORY_LIMIT):
        self.entries = []
        self.index = -1
        self.limit = limit

    def push(self, pos):
        """新しいジャンプ先を記録する。同じ位置の連続は積まない。"""
        if pos is None:
            return
        if 0 <= self.index < len(self.entries) \
                and self.entries[self.index] == pos:
            return
        del self.entries[self.index + 1:]
        self.entries.append(pos)
        if len(self.entries) > self.limit:
            del self.entries[:len(self.entries) - self.limit]
        self.index = len(self.entries) - 1

    def back(self, current=None):
        """1つ前の位置を返す。なければ None。

        current を渡すと、履歴の現在地が実位置とずれている場合に
        まず現在地を積んでから戻る (ジャンプ直後の戻り先が
        ジャンプ元になる)。
        """
        if current is not None and (
                self.index < 0
                or self.entries[self.index] != current):
            self.push(current)
        if self.index <= 0:
            return None
        self.index -= 1
        return self.entries[self.index]

    def forward(self):
        if self.index >= len(self.entries) - 1:
            return None
        self.index += 1
        return self.entries[self.index]


class Bookmarks:
    """ファイルごとのブックマーク行集合。"""

    def __init__(self):
        self.by_file = {}

    def toggle(self, key, line):
        """line のブックマークを切り替え、付けたら True。"""
        lines = self.by_file.setdefault(key, set())
        if line in lines:
            lines.discard(line)
            if not lines:
                del self.by_file[key]
            return False
        lines.add(line)
        return True

    def remove(self, key, line):
        """line のブックマークを消し、消せたら True。"""
        lines = self.by_file.get(key)
        if not lines or line not in lines:
            return False
        lines.discard(line)
        if not lines:
            del self.by_file[key]
        return True

    def lines_for(self, key):
        return sorted(self.by_file.get(key, ()))

    def next_line(self, key, current, direction=1):
        """current より後 (direction=1) / 前のブックマーク行。循環する。"""
        lines = self.lines_for(key)
        if not lines:
            return None
        if direction > 0:
            for line in lines:
                if line > current:
                    return line
            return lines[0]
        for line in reversed(lines):
            if line < current:
                return line
        return lines[-1]

    def all_entries(self):
        """[(key, line), ...] をキー・行順で返す。"""
        out = []
        for key in sorted(self.by_file, key=lambda k: str(k)):
            for line in sorted(self.by_file[key]):
                out.append((key, line))
        return out
