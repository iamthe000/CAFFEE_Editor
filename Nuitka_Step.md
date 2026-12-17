## How to Speed Up with Nuitka(debian only　※and chromeOS of Linux-Shell)

```
python3 -m venv myenv
source myenv/bin/activate
pip install nuitka
sudo apt install patchelf
cd CAFFEE_Editor
python -m nuitka --standalone caffee.py
# Build from the full source tree: caffee.py imports caffee_text.py,
# caffee_constants.py, caffee_draw.py and caffee_features.py, and
# Nuitka picks those up from the same directory.
cd caffee.dist
export LANG="C.UTF-8"
./caffee.bin
```

### Troubleshooting: Japanese Text Rendering Issues

If Japanese text appears corrupted or garbled when running the application, the issue may be caused by insufficient locale settings in the environment.

---

## Solution 1: Set Locale at Runtime (Recommended)

The simplest fix is to specify a UTF-8 locale before running the program.

```bash
# Set a general-purpose UTF-8 locale
export LANG="C.UTF-8"
export LC_ALL="C.UTF-8"

# Run
./caffee.bin
```

---

## Solution 2: Modify the Source Code (Most Robust)

If the above does not solve the issue, or if you need a more portable binary, embed the locale configuration for `curses` directly into `caffee.py` before recompiling.

Add the following two lines at the top of `main(stdscr, start_time)`, then compile again with Nuitka:

```python
def main(stdscr, start_time):
    import locale  # added
    locale.setlocale(locale.LC_ALL, '')  # added
    curses.raw()
    # ...
```
