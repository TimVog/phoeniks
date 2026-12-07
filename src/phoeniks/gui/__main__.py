"""python -m phoeniks.gui, the same as the phoeniks-gui command."""

from .run import start

# The worker processes import this module again, under another name, and must not start a
# second program
if __name__ == "__main__":
    start()
