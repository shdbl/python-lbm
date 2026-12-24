"""Native folder picker, isolated from the HTTP server's request threads."""
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog


def main():
    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
        folder = filedialog.askdirectory(parent=root, initialdir=sys.argv[1],
                                         title="选择 python-lbm 本地试验目录")
        if folder:
            print(Path(folder))
    finally:
        root.destroy()


if __name__ == "__main__":
    main()
