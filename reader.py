import os
import sqlite3
import sys
import tkinter as tk
from contextlib import suppress
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageTk
from tkinterdnd2 import DND_FILES, TkinterDnD

from books import Book

PANEL = "#27232d"
PAPER = "#19171e"
INK = "#fcf5e9"
AMBER = "#ffc868"
MUTED = "#c6bac9"
SURFACE = "#39333f"
ASSETS = Path(__file__).resolve().parent / "assets"


class Reader(TkinterDnD.Tk):
    def __init__(self):
        super().__init__()
        self.title("B-Reader")
        self.geometry("1040x740")
        self.minsize(760, 440)
        self.configure(bg=PANEL)
        self.option_add("*Font", ("Segoe UI", 10))
        self.book = None
        self.index = 0
        self.zoom = 1.0
        self.fit_width = False
        self.pending = None
        data = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "B-Reader"
        data.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(data / "lecturas.sqlite3")
        self.db.execute("CREATE TABLE IF NOT EXISTS recent(path TEXT PRIMARY KEY, page INTEGER, used INTEGER)")
        self.iconbitmap(str(ASSETS / "reader.ico"))
        with Image.open(ASSETS / "mark.png") as mark:
            self.mark = ImageTk.PhotoImage(mark.resize((34, 34), Image.Resampling.LANCZOS))
        with Image.open(ASSETS / "leaves.png") as leaves:
            self.art = ImageTk.PhotoImage(leaves.resize((240, 162), Image.Resampling.LANCZOS))
        top = self.top = tk.Frame(self, bg=PANEL, padx=16, pady=10)
        top.pack(fill="x")
        tk.Label(top, image=self.mark, bg=PANEL).pack(side="left", padx=(0, 8))
        self.label(top, "B-Reader", 15).pack(side="left", padx=(0, 20))
        self.open_button = self.button(top, "Abrir…", self.pick, True)
        recent = tk.Menubutton(top, text="Recientes ▾", bg=PANEL, fg=INK,
                               activebackground=PANEL, activeforeground=AMBER)
        recent.pack(side="left", padx=6)
        self.menu = tk.Menu(recent, tearoff=False, postcommand=self.populate_recent)
        recent.configure(menu=self.menu)
        self.focus_button = self.button(top, "Pantalla completa", self.fullscreen, side="right")
        self.home_button = self.button(top, "Biblioteca", self.show_home, side="right")
        bottom = self.bottom = tk.Frame(self, bg=PANEL, padx=12, pady=8)
        bottom.pack(side="bottom", fill="x")
        self.progress = tk.Canvas(bottom, bg=SURFACE, height=2, highlightthickness=0)
        self.progress.pack(side="bottom", fill="x", pady=(5, 0))
        self.progress.bind("<Configure>", lambda _: self.update_progress())
        self.prev = self.button(bottom, "‹ Anterior", lambda: self.go(self.index - 1))
        self.page_text = tk.StringVar(value="—")
        self.page_button = self.button(bottom, "", self.jump)
        self.page_button.configure(textvariable=self.page_text)
        self.next = self.button(bottom, "Siguiente ›", lambda: self.go(self.index + 1))
        self.mode = self.button(bottom, "Ajustar al ancho", self.toggle_fit, side="right")
        self.button(bottom, "+", lambda: self.magnify(1.25), side="right")
        self.percent = self.label(bottom, "100 %")
        self.percent.pack(side="right", padx=5)
        self.button(bottom, "−", lambda: self.magnify(0.8), side="right")
        body = self.body = tk.Frame(self, bg=PAPER)
        body.pack(expand=True, fill="both")
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TScrollbar", background=SURFACE, troughcolor=PAPER,
                        bordercolor=PAPER, lightcolor=SURFACE, darkcolor=SURFACE,
                        arrowcolor=MUTED, arrowsize=12)
        style.map("TScrollbar", background=[("active", "#594d62")])
        self.canvas = tk.Canvas(body, bg=PAPER, highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        for orient, row, col, sticky in [("vertical", 0, 1, "ns"), ("horizontal", 1, 0, "ew")]:
            vertical = orient == "vertical"
            bar = ttk.Scrollbar(body, orient=orient, command=self.canvas.yview if vertical else self.canvas.xview)
            bar.grid(row=row, column=col, sticky=sticky)
            self.canvas.configure(**{("yscrollcommand" if vertical else "xscrollcommand"): bar.set})
        self.welcome = tk.Frame(self, bg=PAPER)
        self.shelf = tk.Frame(self.welcome, bg=PAPER)
        self.shelf.place(relx=.5, rely=.5, relwidth=.86, anchor="center")
        hero = tk.Frame(self.shelf, bg=PANEL)
        hero.pack(fill="x")
        tk.Label(hero, image=self.art, bg="#42344f", bd=0).pack(side="right")
        intro = tk.Frame(hero, bg=PANEL)
        intro.pack(side="left", padx=24)
        tk.Label(intro, text="Biblioteca", font=("Georgia", 27), fg=INK,
                 bg=PANEL).pack(anchor="w")
        tk.Label(intro, text="Arrastra aquí un PDF, CBR o CBZ.",
                 fg=MUTED, bg=PANEL).pack(anchor="w", pady=(4, 12))
        self.button(intro, "Abrir archivo…", self.pick, True)
        self.recent_list = tk.Frame(self.shelf, bg=PAPER)
        self.recent_list.pack(fill="x", pady=(16, 0))
        self.show_home()
        self.drop_target_register(DND_FILES)
        self.dnd_bind("<<Drop>>", self.drop)
        keys = {"<Control-o>": self.pick, "<Right>": lambda: self.go(self.index + 1),
                "<Left>": lambda: self.go(self.index - 1), "<Next>": lambda: self.go(self.index + 1),
                "<Prior>": lambda: self.go(self.index - 1), "<Home>": lambda: self.go(0),
                "<End>": lambda: self.go(self.book.count - 1) if self.book else None,
                "<Control-g>": self.jump, "<F11>": self.fullscreen,
                "<Escape>": lambda: self.set_fullscreen(False)}
        for key, action in keys.items():
            self.bind(key, lambda event, fn=action: fn())
        self.canvas.bind("<Configure>", lambda e: self.schedule())
        self.canvas.bind("<MouseWheel>", self.wheel)
        self.protocol("WM_DELETE_WINDOW", self.quit_reader)
        self.navigation()

    def show_home(self):
        if self.book:
            self.book.close()
            self.book = None
        self.canvas.delete("all")
        self.photo = None
        self.body.pack_forget()
        self.bottom.pack_forget()
        self.open_button.pack_forget()
        self.focus_button.pack_forget()
        self.home_button.pack_forget()
        self.title("Biblioteca · B-Reader")
        self.welcome.pack(fill="both", expand=True)
        for child in self.recent_list.winfo_children():
            child.destroy()
        rows = self.db.execute("SELECT path, page FROM recent ORDER BY used DESC, rowid DESC LIMIT 3")
        for i, (path, page) in enumerate(rows):
            if i == 0:
                tk.Label(self.recent_list, text="Continuar leyendo", font=("Segoe UI", 12, "bold"),
                         bg=PAPER, fg=INK).pack(anchor="w", pady=(0, 6))
            row = tk.Frame(self.recent_list, bg=PANEL)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=Path(path).suffix[1:].upper(), width=5, bg=PANEL,
                     fg=AMBER, font=("Segoe UI", 9, "bold")).pack(side="left", padx=8)
            tk.Label(row, text=f"Pág. {page + 1}", fg=MUTED, bg=PANEL).pack(side="right", padx=12)
            tk.Button(row, text=Path(path).name, command=lambda p=path: self.open_book(p),
                      anchor="w", bd=0, relief="flat", bg=PANEL, fg=INK,
                      activebackground=SURFACE, activeforeground=INK, pady=5,
                      cursor="hand2").pack(side="left", fill="x", expand=True)

    def label(self, parent, text, size=10):
        return tk.Label(parent, text=text, font=("Segoe UI", size), bg=PANEL, fg=INK)

    def button(self, parent, text, command, accent=False, side="left"):
        button = tk.Button(parent, text=text, command=command, relief="flat", bd=0,
                           bg=AMBER if accent else SURFACE, fg=PAPER if accent else INK,
                           activebackground="#e6ae55" if accent else "#54485b", activeforeground=PAPER if accent else INK, padx=10, pady=5, cursor="hand2")
        button.pack(side=side, padx=2)
        return button

    def pick(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[
            ("Libros y cómics", "*.pdf *.cbr *.cbz"), ("PDF", "*.pdf"),
            ("Cómic RAR", "*.cbr"), ("Cómic ZIP", "*.cbz")])
        if path:
            self.open_book(path)

    def drop(self, event):
        paths = self.tk.splitlist(event.data)
        if paths:
            self.open_book(paths[0])

    def populate_recent(self):
        self.menu.delete(0, "end")
        rows = self.db.execute("SELECT path FROM recent ORDER BY used DESC, rowid DESC LIMIT 10").fetchall()
        for (path,) in rows:
            self.menu.add_command(label=Path(path).name, command=lambda p=path: self.open_book(p))
        if not rows:
            self.menu.add_command(label="Sin lecturas recientes", state="disabled")

    def open_book(self, path):
        try:
            book = Book(path)
        except Exception as exc:
            messagebox.showerror("No se pudo abrir el archivo", str(exc), parent=self)
            return
        if self.book:
            self.book.close()
        self.book = book
        row = self.db.execute("SELECT page FROM recent WHERE path=?", (str(book.path),)).fetchone()
        self.index = min(max(0, row[0]), book.count - 1) if row else 0
        self.welcome.pack_forget()
        self.open_button.pack(side="left", padx=2)
        self.focus_button.pack(side="right", padx=2)
        self.home_button.pack(side="right", padx=2)
        self.bottom.pack(side="bottom", fill="x")
        self.body.pack(expand=True, fill="both")
        self.title(f"{book.path.name} · B-Reader")
        self.go(self.index)

    def update_progress(self):
        self.progress.delete("all")
        if self.book:
            end = self.progress.winfo_width() * (self.index + 1) / self.book.count
            self.progress.create_rectangle(0, 0, end, 2, fill=AMBER, outline="")

    def navigation(self):
        self.update_progress()
        count = self.book.count if self.book else 0
        self.page_text.set(f"{self.index + 1} / {count}" if count else "—")
        self.prev.configure(state="normal" if self.index > 0 else "disabled")
        self.next.configure(state="normal" if self.index + 1 < count else "disabled")
        self.page_button.configure(state="normal" if count else "disabled")

    def go(self, index):
        if not self.book or not 0 <= index < self.book.count:
            return
        self.index = index
        self.canvas.xview_moveto(0)
        self.canvas.yview_moveto(0)
        self.navigation()
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO recent VALUES(?,?,strftime('%s','now'))",
                            (str(self.book.path), index))
        self.schedule()

    def jump(self):
        if self.book:
            number = simpledialog.askinteger("Ir a página", f"Página (1–{self.book.count})",
                                             parent=self, initialvalue=self.index + 1,
                                             minvalue=1, maxvalue=self.book.count)
            if number:
                self.go(number - 1)

    def toggle_fit(self):
        self.fit_width = not self.fit_width
        self.mode.configure(text="Ver página entera" if self.fit_width else "Ajustar al ancho")
        self.zoom = 1
        self.percent.configure(text="100 %")
        self.schedule()

    def magnify(self, factor):
        self.zoom = min(4, max(.25, self.zoom * factor))
        self.percent.configure(text=f"{self.zoom:.0%}")
        self.schedule()

    def wheel(self, event):
        if event.state & 4:
            self.magnify(1.25 if event.delta > 0 else .8)
        else:
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def fullscreen(self):
        if self.book:
            self.set_fullscreen(not self.attributes("-fullscreen"))

    def set_fullscreen(self, active):
        self.attributes("-fullscreen", active)
        if active:
            self.top.pack_forget()
        elif not self.top.winfo_manager():
            self.top.pack(side="top", fill="x", before=self.bottom if self.book else self.welcome)

    def schedule(self):
        if self.pending:
            self.after_cancel(self.pending)
        if self.book:
            self.pending = self.after(20, self.draw)
        else:
            self.pending = None

    def draw(self):
        self.pending = None
        if not self.book:
            return
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        self.canvas.delete("all")
        try:
            image = self.book.render(self.index, max(1, w-16), max(1, h-16), self.fit_width, self.zoom)
            self.photo = ImageTk.PhotoImage(image)
            area = max(w, image.width+16), max(h, image.height+16)
            self.canvas.configure(scrollregion=(0, 0, *area))
            self.canvas.create_image(area[0]//2, area[1]//2, image=self.photo)
        except Exception as exc:
            self.canvas.configure(scrollregion=(0, 0, w, h))
            self.canvas.create_text(w//2, h//2, fill=INK, width=max(100, w-60),
                                    text=f"No se pudo mostrar esta página.\n{exc}", justify="center")

    def quit_reader(self):
        if self.pending:
            self.after_cancel(self.pending)
        if self.book:
            self.book.close()
        self.db.close()
        self.destroy()


if __name__ == "__main__":
    import ctypes
    with suppress(OSError, AttributeError):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    app = Reader()
    if len(sys.argv) > 1:
        app.after(100, lambda: app.open_book(sys.argv[1]))
    app.mainloop()
