"""quote演算子/sigil/PHPモードでの :delcomm 回帰テスト。"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_comments import delete_comments


class TestDelcommQuoteOperators(unittest.TestCase):
    def check(self, lang, lines, expected):
        rules = copy.deepcopy(caffee.DEFAULT_SYNTAX_RULES[lang])
        out, _count = delete_comments(lines, rules)
        self.assertEqual(out, expected, (lang, lines))

    def test_ruby_percent_literals(self):
        self.check(
            "ruby",
            ["x = %w[a#b c] # comment",
             "y = %i[a#b] # c",
             "z = %q{a#b} # c",
             "w = %W[a#{foo}b] # c",
             "v = %(a#b) # c",
             "puts %w[a#b] # c",
             "n = a % 2 # c"],
            ["x = %w[a#b c] ",
             "y = %i[a#b] ",
             "z = %q{a#b} ",
             "w = %W[a#{foo}b] ",
             "v = %(a#b) ",
             "puts %w[a#b] ",
             "n = a % 2 "])

    def test_ruby_regex_literal(self):
        self.check(
            "ruby",
            ["r = /a#b/ # c",
             "s = %r{a#b} # c",
             "t = a / b / c # division"],
            ["r = /a#b/ ",
             "s = %r{a#b} ",
             "t = a / b / c "])

    def test_perl_quote_operators(self):
        self.check(
            "perl",
            ["my $x = q{a#b}; # c",
             "my $y = qq{a#b}; # c",
             "my @a = qw(a#b c); # c",
             "my $r = qr/a#b/; # c",
             "$s =~ s/a#b/c#d/; # c",
             "$s =~ s{pat}{rep#x}; # c",
             "$s =~ tr/a-z/A-Z/; # c",
             "my $z = qx{echo #hi}; # c",
             "$h{q} = 1; # c"],
            ["my $x = q{a#b}; ",
             "my $y = qq{a#b}; ",
             "my @a = qw(a#b c); ",
             "my $r = qr/a#b/; ",
             "$s =~ s/a#b/c#d/; ",
             "$s =~ s{pat}{rep#x}; ",
             "$s =~ tr/a-z/A-Z/; ",
             "my $z = qx{echo #hi}; ",
             "$h{q} = 1; "])

    def test_elixir_sigils(self):
        self.check(
            "elixir",
            ["x = ~s(a#b) # c",
             "y = ~w(a#b c) # c",
             "z = ~r/a#b/ # c",
             "w = ~S|a#b| # c",
             'v = ~s"""',
             "a#b",
             '""" # c'],
            ["x = ~s(a#b) ",
             "y = ~w(a#b c) ",
             "z = ~r/a#b/ ",
             "w = ~S|a#b| ",
             'v = ~s"""',
             "a#b",
             '""" '])

    def test_php_html_mode(self):
        self.check(
            "php",
            ["<p># html // html /* html */</p>",
             "<?php echo 1; // c ?>",
             "<p># html2</p> <!-- html comment -->",
             "<?= $x ?> # after",
             "<?php echo 2; # c ?> tail # html",
             "<?php /* c ?> still comment */ echo 3; ?>",
             '<a href="<?php echo $x; // c ?>"># html</a>'],
            ["<p># html // html /* html */</p>",
             "<?php echo 1; ?>",
             "<p># html2</p> ",
             "<?= $x ?> # after",
             "<?php echo 2; ?> tail # html",
             "<?php  echo 3; ?>",
             '<a href="<?php echo $x; ?>"># html</a>'])

    def test_js_postfix_division(self):
        self.check(
            "javascript",
            ["x++ / 2; // comment",
             "x-- / 2; // comment",
             "y = a++ / b; // c",
             "let r = /a/; // c"],
            ["x++ / 2; ",
             "x-- / 2; ",
             "y = a++ / b; ",
             "let r = /a/; "])


if __name__ == "__main__":
    unittest.main()
