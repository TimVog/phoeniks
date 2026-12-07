"""python -m phoeniks.gui, the same as the phoeniks-gui command."""

from .run import start

# multiprocessing's spawned workers never run this module again, the guard keeps it that way
# for anyone who imports it
if __name__ == "__main__":
    start()
