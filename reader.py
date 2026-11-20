import os
import sqlite3
import sys
import tkinter as tk
import unicodedata
from contextlib import suppress
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageOps, ImageTk
from tkinterdnd2 import DND_FILES, TkinterDnD

from books import Book

PANEL = "#182329"
PAPER = "#0c1318"
INK = "#f4efdf"
ACCENT = "#c8dec1"
MUTED = "#b8c5bf"
SURFACE = "#29383c"
ASSETS = Path(__file__).resolve().parent / "assets"


def search_text(text):
    folded = unicodedata.normalize("NFD", text.casefold())
    return "".join(c for c in folded if not unicodedata.combining(c))


def parse_tags(text):
    tags = {}
    for part in text.split(","):
        label = " ".join(part.split())
        if label:
            tags.setdefault(search_text(label), label)
    return tags


class TagFilter(ttk.Combobox):
    def __init__(self, parent, refresh):
        super().__init__(parent, state="readonly", width=18, style="Tags.TCombobox")
        self.bind("<<ComboboxSelected>>", lambda _: refresh())
        self.bindtags(tuple(tag for tag in self.bindtags() if tag != str(self.winfo_toplevel())))
        self.keys = [""]

    def set_options(self, groups, reset=False):
        previous = self.selected() if not reset else ""
        labels = {}
        for group in groups:
            for key, label in group.items():
                labels.setdefault(key, label)
        self.keys = ["", *sorted(labels)]
        self.configure(values=["Todas las etiquetas", *["# " + labels[k] for k in self.keys[1:]]])
        self.current(self.keys.index(previous) if previous in labels else 0)

    def selected(self):
        return self.keys[max(0, self.current())]


class BookmarkDialog(simpledialog.Dialog):
    def __init__(self, parent, page, name, title, tags=""):
        self.page = page
        self.name = name
        self.tags = tags
        super().__init__(parent, title=title)

    def body(self, frame):
        self.configure(bg=PANEL)
        frame.configure(bg=PANEL, padx=10, pady=8)
        tk.Label(frame, text=f"Página {self.page + 1}", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 12, "bold")).pack(anchor="w")
        tk.Label(frame, text="Nombre de la escena (opcional)", bg=PANEL,
                 fg=INK).pack(anchor="w", pady=(8, 3))
        self.entry = tk.Entry(frame, width=36, bg=SURFACE, fg=INK, insertbackground=INK,
                              selectbackground=ACCENT, selectforeground=PAPER, relief="flat")
        self.entry.pack(fill="x", ipady=5)
        self.entry.insert(0, self.name)
        self.entry.selection_range(0, "end")
        tk.Label(frame, text="Etiquetas (separadas por comas)", bg=PANEL,
                 fg=INK).pack(anchor="w", pady=(10, 3))
        self.tag_entry = tk.Entry(frame, width=36, bg=SURFACE, fg=INK, insertbackground=INK,
                                  selectbackground=ACCENT, selectforeground=PAPER, relief="flat")
        self.tag_entry.pack(fill="x", ipady=5)
        self.tag_entry.insert(0, self.tags)
        return self.entry

    def buttonbox(self):
        bar = tk.Frame(self, bg=PANEL, padx=15, pady=8)
        bar.pack(fill="x")
        tk.Button(bar, text="Guardar", command=self.ok, bg=ACCENT, fg=PAPER,
                  relief="flat", padx=12).pack(side="right")
        tk.Button(bar, text="Cancelar", command=self.cancel, bg=SURFACE, fg=INK,
                  relief="flat", padx=12).pack(side="right", padx=5)
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)

    def apply(self):
        self.result = self.entry.get().strip(), ", ".join(parse_tags(self.tag_entry.get()).values())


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
        self.manga = False
        self.double = False
        self.reset_view = False
        self.bookmark_names = {}
        self.visible_bookmarks = []
        self.focus_bookmark = False
        self.show_thumbs = False
        self.thumb_job = None
        self.thumb_images = {}
        self.zoom = 1.0
        self.fit_width = False
        self.pending = None
        data = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "B-Reader"
        data.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(data / "lecturas.sqlite3")
        self.db.execute("CREATE TABLE IF NOT EXISTS recent(path TEXT PRIMARY KEY, page INTEGER, used INTEGER)")
        self.db.execute("CREATE TABLE IF NOT EXISTS reading_modes("
                        "path TEXT PRIMARY KEY, manga INTEGER NOT NULL, spread INTEGER NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS bookmarks("
                        "path TEXT NOT NULL, page INTEGER NOT NULL, PRIMARY KEY(path, page))")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in self.db.execute("PRAGMA table_info(bookmarks)")}
            if "name" not in columns:
                self.db.execute("ALTER TABLE bookmarks ADD COLUMN name TEXT NOT NULL DEFAULT ''")
            if "tags" not in columns:
                self.db.execute("ALTER TABLE bookmarks ADD COLUMN tags TEXT NOT NULL DEFAULT ''")
        icon_path = str(ASSETS / "reader.ico")
        self.iconbitmap(default=icon_path)
        self.iconbitmap(icon_path)
        with Image.open(ASSETS / "mark.png") as mark:
            self.mark = ImageTk.PhotoImage(mark.resize((34, 34), Image.Resampling.LANCZOS))
        with Image.open(ASSETS / "astro-skull.webp") as banner:
            self.hero_art = banner.convert("RGB")
        self.tool_icons = {}
        with Image.open(ASSETS / "reading-tools.png") as sheet:
            for i, text in enumerate(("Miniaturas", "Doble página", "Manga", "Marcadores")):
                self.tool_icons[text] = tuple(
                    ImageTk.PhotoImage(sheet.crop((i*24, y, i*24+24, y+24)).resize(
                        (18, 18), Image.Resampling.LANCZOS)) for y in (0, 24))
        self.covers = {}
        self.cover_jobs = []
        top = self.top = tk.Frame(self, bg=PANEL, padx=16, pady=10)
        top.pack(fill="x")
        tk.Label(top, image=self.mark, bg=PANEL).pack(side="left", padx=(0, 8))
        tk.Label(top, text="B-Reader", font=("Segoe UI Semibold", 16), bg=PANEL, fg=INK).pack(side="left", padx=(0, 20))
        self.open_button = self.button(top, "Abrir…", self.pick, True)
        recent = tk.Menubutton(top, text="Recientes ▾", bg=PANEL, fg=INK,
                               activebackground=PANEL, activeforeground=ACCENT)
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
        self.left_button = self.button(bottom, "‹ Anterior", lambda: self.turn_horizontal(-1))
        self.page_text = tk.StringVar(value="—")
        self.page_button = self.button(bottom, "", self.jump)
        self.page_button.configure(textvariable=self.page_text)
        self.right_button = self.button(bottom, "Siguiente ›", lambda: self.turn_horizontal(1))
        self.mode = self.button(bottom, "Ajustar al ancho", self.toggle_fit, side="right")
        self.button(bottom, "+", lambda: self.magnify(1.25), side="right")
        self.percent = self.label(bottom, "100 %")
        self.percent.pack(side="right", padx=5)
        self.button(bottom, "−", lambda: self.magnify(0.8), side="right")
        body = self.body = tk.Frame(self, bg=PAPER)
        body.pack(expand=True, fill="both")
        body.rowconfigure(1, weight=1)
        body.columnconfigure(1, weight=1)
        tools = tk.Frame(body, bg=PANEL, padx=12, pady=4)
        tools.grid(row=0, column=0, columnspan=3, sticky="ew")
        self.thumbs_button = self.button(tools, "Miniaturas", self.toggle_thumbs)
        self.double_button = self.button(tools, "Doble página", self.toggle_double)
        self.manga_button = self.button(tools, "Manga", self.toggle_manga)
        self.bookmark_button = self.button(tools, "Marcadores", self.toggle_bookmarks)
        self.bookmark_panel = tk.Frame(body, bg=PANEL, padx=10, pady=8)
        self.label(self.bookmark_panel, "Marcadores", 12).pack(anchor="w", pady=(0, 6))
        self.mark_controls = tk.Frame(self.bookmark_panel, bg=PANEL)
        self.mark_controls.pack(fill="x")
        self.label(self.bookmark_panel, "Buscar por nombre").pack(anchor="w", pady=(10, 2))
        search_row = tk.Frame(self.bookmark_panel, bg=SURFACE)
        search_row.pack(fill="x")
        self.bookmark_query = tk.StringVar()
        self.search_entry = tk.Entry(search_row, textvariable=self.bookmark_query, width=16,
                                     relief="flat", bg=SURFACE, fg=INK, insertbackground=INK,
                                     selectbackground=ACCENT, selectforeground=PAPER)
        self.search_entry.pack(side="left", fill="x", expand=True, padx=5, ipady=4)
        # Keep reader shortcuts out of text editing while preserving native Entry bindings.
        self.search_entry.bindtags(tuple(tag for tag in self.search_entry.bindtags()
                                         if tag != str(self)))
        tk.Button(search_row, text="×", command=lambda: self.bookmark_query.set(""),
                  relief="flat", bg=SURFACE, fg=MUTED, activebackground=PANEL,
                  activeforeground=INK, cursor="hand2").pack(side="right")
        self.comic_tags = TagFilter(self.bookmark_panel, self.filter_bookmarks)
        self.comic_tags.pack(fill="x", pady=(4, 0))
        self.saved_label = self.label(self.bookmark_panel, "")
        self.saved_label.pack(anchor="w", pady=(12, 4))
        self.rename_button = self.button(self.bookmark_panel, "Editar marcador…",
                                         self.rename_bookmark, side="bottom")
        self.rename_button.pack_configure(fill="x", pady=(6, 0))
        listing = tk.Frame(self.bookmark_panel, bg=PANEL)
        listing.pack(fill="both", expand=True)
        self.mark_list = tk.Listbox(listing, width=25, bg=SURFACE, fg=INK,
                                    selectbackground=ACCENT, selectforeground=PAPER,
                                    relief="flat", bd=0, highlightthickness=0,
                                    activestyle="none", exportselection=False, cursor="hand2")
        mark_scroll = ttk.Scrollbar(listing, orient="vertical", command=self.mark_list.yview)
        self.mark_list.configure(yscrollcommand=mark_scroll.set)
        horizontal = ttk.Scrollbar(listing, orient="horizontal", command=self.mark_list.xview)
        self.mark_list.configure(xscrollcommand=horizontal.set)
        listing.rowconfigure(0, weight=1)
        listing.columnconfigure(0, weight=1)
        self.mark_list.grid(row=0, column=0, sticky="nsew")
        mark_scroll.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.bookmark_query.trace_add("write", self.filter_bookmarks)
        self.mark_list.bind("<F2>", self.rename_bookmark)
        self.mark_list.bind("<<ListboxSelect>>", lambda _: self.update_rename_button())
        self.mark_list.bind("<ButtonRelease-1>", self.click_bookmark)
        self.mark_list.bind("<Return>", self.visit_selected_bookmark)
        self.rail = tk.Frame(body, bg=PANEL)
        self.thumbs = tk.Canvas(self.rail, width=116, bg=PANEL, highlightthickness=0,
                                yscrollincrement=12, cursor="hand2")
        self.thumbs.pack(side="left", fill="y", expand=True)
        scroll = ttk.Scrollbar(self.rail, orient="vertical", command=self.scroll_thumbs)
        scroll.pack(side="right", fill="y")
        self.thumbs.configure(yscrollcommand=scroll.set)
        self.thumbs.bind("<Configure>", lambda _: self.refresh_thumbs())
        self.thumbs.bind("<MouseWheel>", lambda e: self.scroll_thumbs(
            "scroll", -3 if e.delta > 0 else 3, "units"))
        self.thumbs.bind("<Button-1>", lambda e: self.go(int(self.thumbs.canvasy(e.y) // 140)))

        style = ttk.Style(self)
        style.theme_use("clam")
        style.map("Tags.TCombobox", fieldbackground=[("readonly", SURFACE)],
                  foreground=[("readonly", INK)], selectbackground=[("readonly", SURFACE)],
                  selectforeground=[("readonly", INK)])
        style.configure("Tags.TCombobox", background=PANEL, arrowcolor=ACCENT, bordercolor=SURFACE)
        self.option_add("*TCombobox*Listbox.background", SURFACE)
        self.option_add("*TCombobox*Listbox.foreground", INK)
        style.configure("TScrollbar", background=SURFACE, troughcolor=PAPER,
                        bordercolor=PAPER, lightcolor=SURFACE, darkcolor=SURFACE,
                        arrowcolor=MUTED, arrowsize=12)
        style.map("TScrollbar", background=[("active", "#526461")])
        self.canvas = tk.Canvas(body, bg=PAPER, highlightthickness=0)
        self.canvas.grid(row=1, column=1, sticky="nsew")
        for orient, row, col, sticky in [("vertical", 1, 2, "ns"), ("horizontal", 2, 1, "ew")]:
            vertical = orient == "vertical"
            bar = ttk.Scrollbar(body, orient=orient, command=self.canvas.yview if vertical else self.canvas.xview)
            bar.grid(row=row, column=col, sticky=sticky)
            self.canvas.configure(**{("yscrollcommand" if vertical else "xscrollcommand"): bar.set})
        self.welcome = tk.Frame(self, bg=PAPER)
        self.shelf = tk.Frame(self.welcome, bg=PAPER)
        self.shelf.pack(fill="both", expand=True, padx=22, pady=(14, 8))
        self.hero = tk.Canvas(self.shelf, bg=PAPER, bd=0, highlightthickness=0)
        self.hero.pack(fill="x")
        self.hero.bind("<Configure>", self.draw_hero)
        self.welcome.bind("<Configure>", self.size_library)
        self.hero_open = tk.Button(self.hero, text="  Abrir archivo…  ", command=self.pick,
                                   bg=ACCENT, fg=PAPER, activebackground="#e1eac6",
                                   relief="flat", bd=0, padx=8, pady=5,
                                   font=("Segoe UI Semibold", 10), cursor="hand2")
        search = tk.Frame(self.shelf, bg=PAPER)
        search.pack(fill="x", pady=(10, 0))
        tk.Label(search, text="Buscar escenas", bg=PAPER, fg=INK,
                 font=("Segoe UI Semibold", 14)).pack(anchor="w")
        field = tk.Frame(search, bg=SURFACE, highlightbackground="#495c5c", highlightthickness=1)
        field.pack(fill="x", pady=(4, 0))
        tk.Label(field, text="", font=("Segoe MDL2 Assets", 12),
                 fg=ACCENT, bg=SURFACE).pack(side="left", padx=(10, 0))
        self.library_query = tk.StringVar()
        self.library_entry = tk.Entry(field, textvariable=self.library_query, bg=SURFACE,
                                      fg=INK, insertbackground=ACCENT, relief="flat",
                                      selectbackground=ACCENT, selectforeground=PAPER)
        self.library_entry.pack(side="left", fill="x", expand=True, padx=8, ipady=4)
        self.library_entry.bindtags(tuple(tag for tag in self.library_entry.bindtags()
                                          if tag != str(self)))
        tk.Button(field, text="×", command=lambda: self.library_query.set(""), bg=SURFACE,
                  fg=MUTED, relief="flat", cursor="hand2").pack(side="right")
        self.library_tags = TagFilter(field, self.filter_library)
        self.library_tags.pack(side="right", padx=(2, 4))
        self.scene_panel = tk.Frame(self.shelf, bg=PAPER)
        self.scene_status = tk.Label(self.scene_panel, fg=MUTED, bg=PAPER)
        self.scene_status.pack(anchor="w")
        style.configure("Scenes.Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=INK, rowheight=25, borderwidth=0)
        style.map("Scenes.Treeview", background=[("selected", ACCENT)],
                  foreground=[("selected", PAPER)])
        style.configure("Scenes.Treeview.Heading", background=SURFACE, foreground=INK,
                        relief="flat", font=("Segoe UI", 9, "bold"))
        self.scenes = ttk.Treeview(self.scene_panel, columns=("scene", "book", "tags", "page"),
                                   show="headings", height=4, style="Scenes.Treeview",
                                   selectmode="browse", cursor="hand2")
        for key, title, width in (("scene", "Escena", 240), ("book", "Cómic", 190), ("tags", "Etiquetas", 160), ("page", "Pág.", 56)):
            self.scenes.heading(key, text=title, anchor="w")
            self.scenes.column(key, width=width, minwidth=40, stretch=key != "page")
        scrollbar = ttk.Scrollbar(self.scene_panel, orient="vertical", command=self.scenes.yview)
        self.scenes.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.scenes.pack(side="left", expand=True, fill="both")
        self.scenes.tag_configure("alternate", background="#202e32")
        self.scenes.bind("<ButtonRelease-1>", self.click_library_scene)
        self.scenes.bind("<Return>", lambda _: self.open_library_scene(self.scenes.focus()))
        self.library_query.trace_add("write", self.filter_library)
        self.recent_list = tk.Frame(self.shelf, bg=PAPER)
        self.recent_list.pack(fill="x", pady=(16, 0))
        self.show_home()
        self.drop_target_register(DND_FILES)
        self.dnd_bind("<<Drop>>", self.drop)
        keys = {"<Control-f>": self.focus_bookmark_search, "<Control-o>": self.pick, "<Right>": lambda: self.turn_horizontal(1),
                "<Left>": lambda: self.turn_horizontal(-1), "<Next>": lambda: self.turn(1),
                "<Prior>": lambda: self.turn(-1), "<Home>": lambda: self.go(0),
                "<End>": lambda: self.go(self.book.count - 1) if self.book else None,
                "<Key-b>": self.toggle_bookmarks, "<Key-m>": self.toggle_manga, "<Key-d>": self.toggle_double, "<Key-t>": self.toggle_thumbs, "<Control-g>": self.jump, "<F11>": self.fullscreen,
                "<Escape>": lambda: self.set_fullscreen(False)}
        for key, action in keys.items():
            self.bind(key, lambda event, fn=action: fn())
        self.canvas.bind("<Configure>", lambda e: self.schedule())
        self.canvas.bind("<MouseWheel>", self.wheel)
        self.protocol("WM_DELETE_WINDOW", self.quit_reader)
        self.navigation()

    def show_home(self):
        self.clear_thumbs()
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
        for job in self.cover_jobs:
            self.after_cancel(job)
        self.cover_jobs.clear()
        rows = self.db.execute("SELECT path, page FROM recent ORDER BY used DESC, rowid DESC LIMIT 3").fetchall()
        if rows:
            tk.Label(self.recent_list, text="Continuar leyendo", font=("Segoe UI Semibold", 15),
                     bg=PAPER, fg=INK).pack(anchor="w", pady=(0, 5))
            cards = tk.Frame(self.recent_list, bg=PAPER)
            cards.pack(fill="x")
            for i, (path, page) in enumerate(rows):
                cards.columnconfigure(i, weight=1, uniform="books")
                self.recent_card(cards, i, Path(path), page)

        rows = self.db.execute("SELECT path, page, name, tags FROM bookmarks WHERE name <> '' OR tags <> '' "
                               "ORDER BY name COLLATE NOCASE, path, page")
        self.library_marks = [(path, page, name, search_text(name), parse_tags(tags))
                              for path, page, name, tags in rows]
        self.library_tags.set_options(row[4] for row in self.library_marks)
        paths = {row[0] for row in self.library_marks}
        filenames = {}
        for path in paths:
            key = Path(path).name.casefold()
            filenames[key] = filenames.get(key, 0) + 1
        self.scene_books = {path: (path if filenames[Path(path).name.casefold()] > 1 else Path(path).name)
                            for path in paths}
        self.filter_library()

    def size_library(self, event):
        # Reserve room for the result list at the smallest supported window height.
        height = max(110, min(330, int(event.height * .47), event.height - 270))
        self.hero.configure(height=height)

    def draw_hero(self, event):
        w, h = event.width, event.height
        if min(w, h) < 2:
            return
        self.hero.delete("all")
        self.hero_photo = ImageTk.PhotoImage(ImageOps.fit(self.hero_art, (w, h),
                                             method=Image.Resampling.LANCZOS, centering=(.72,.42)))
        self.hero.create_image(0, 0, image=self.hero_photo, anchor="nw")
        x = 28 if h > 160 else 16
        size = max(22, min(46, h // 6))
        self.hero.create_text(x, h*.41, anchor="sw", text="Biblioteca",
                              font=("Georgia", size, "bold"), fill=INK)
        self.hero.create_text(x+2, h*.45, anchor="nw", text="Arrastra aquí un PDF, CBR o CBZ.",
                              font=("Segoe UI", 11), fill="#d3dee1")
        self.hero.create_window(x, h*.75, window=self.hero_open, anchor="w")

    def recent_card(self, parent, column, path, page):
        card = tk.Frame(parent, bg=PANEL, highlightbackground="#394c4d", highlightthickness=1)
        card.grid(row=0, column=column, sticky="ew", padx=(0, 6))
        card.columnconfigure(1, weight=1)
        cover = tk.Label(card, text="", font=("Segoe MDL2 Assets", 21), fg=ACCENT, bg=SURFACE)
        cover.grid(row=0, column=0, rowspan=3, sticky="ns", padx=(0, 10))
        kind = tk.Label(card, text=path.suffix[1:].upper(), fg=ACCENT, bg=PANEL,
                        font=("Segoe UI Semibold", 9))
        kind.grid(row=0, column=1, sticky="w", pady=(5, 0))
        title = tk.Button(card, text=path.stem, command=lambda: self.open_book(path),
                          width=1, anchor="w", font=("Segoe UI Semibold", 11),
                          relief="flat", bd=0, padx=0, bg=PANEL, fg=INK,
                          activebackground=SURFACE, activeforeground=INK, cursor="hand2")
        title.grid(row=1, column=1, sticky="ew")
        position = tk.Label(card, text=f"Continuar en la pág. {page + 1}", bg=PANEL, fg=MUTED)
        position.grid(row=2, column=1, sticky="w", pady=(0, 6))
        for widget in (card, cover, kind, position):
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda _: self.open_book(path))
        self.cover_jobs.append(self.after(120 + column * 60, self.load_cover, path, cover))

    def load_cover(self, path, label):
        if self.book or not label.winfo_exists():
            return
        try:
            stamp = path.stat().st_mtime_ns
            cached = self.covers.get(path)
            if cached is None or cached[0] != stamp:
                book = Book(path)
                try:
                    thumb = ImageOps.contain(book.thumbnail(0), (54, 73))
                    cached = stamp, ImageTk.PhotoImage(thumb)
                finally:
                    book.close()
                # Keep only the three most recently requested covers in memory.
                if len(self.covers) >= 3 and path not in self.covers:
                    del self.covers[next(iter(self.covers))]
                self.covers[path] = cached
            label.configure(image=cached[1], text="", width=54)
            label.image = cached[1]
        except Exception:
            # A moved or unreadable file keeps its fallback icon and its recent entry.
            return

    def filter_library(self, *_):
        query = search_text(self.library_query.get().strip())
        self.scenes.delete(*self.scenes.get_children())
        tag = self.library_tags.selected()
        if not query and not tag:
            self.scene_panel.pack_forget()
            self.recent_list.pack(fill="x", pady=(12, 0))
            return
        self.recent_list.pack_forget()
        self.scene_panel.pack(fill="x", pady=(8, 0))
        count = 0
        for i, (path, page, name, folded, tags) in enumerate(self.library_marks):
            if query in folded and (not tag or tag in tags):
                self.scenes.insert("", "end", iid=str(i), tags=(("alternate",) if count % 2 else ()), values=(name or f"Página {page + 1}",
                                   self.scene_books[path], ", ".join(tags.values()), page + 1))
                count += 1
        self.scene_status.configure(text=f"Escenas encontradas: {count}" if count else "Sin coincidencias")

    def click_library_scene(self, event):
        if self.scenes.identify_region(event.x, event.y) in ("tree", "cell"):
            self.open_library_scene(self.scenes.identify_row(event.y))

    def open_library_scene(self, row):
        if row:
            path, page = self.library_marks[int(row)][:2]
            self.open_book(path, bookmark_page=page)

    def label(self, parent, text, size=10):
        return tk.Label(parent, text=text, font=("Segoe UI", size), bg=PANEL, fg=INK)

    def button(self, parent, text, command, accent=False, side="left"):
        button = tk.Button(parent, text=text, command=command, relief="flat", bd=0,
                           bg=ACCENT if accent else SURFACE, fg=PAPER if accent else INK,
                           activebackground="#e1eac6" if accent else "#3e5558", activeforeground=PAPER if accent else INK, padx=10, pady=5, cursor="hand2")
        if text in self.tool_icons:
            button.configure(image=self.tool_icons[text][0], compound="left", text="  " + text)
        button.pack(side=side, padx=2)
        return button

    def style_tool(self, button, active):
        button.configure(bg=ACCENT if active else SURFACE, fg=PAPER if active else INK,
                         image=self.tool_icons[button.cget("text").strip()][int(active)])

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

    def open_book(self, path, *, bookmark_page=None):
        try:
            book = Book(path)
        except Exception as exc:
            messagebox.showerror("No se pudo abrir el archivo", str(exc), parent=self)
            return
        if bookmark_page is not None and not 0 <= bookmark_page < book.count:
            book.close()
            messagebox.showwarning("Marcador fuera de rango",
                                   "La página guardada ya no existe en este archivo.", parent=self)
            return
        if self.book:
            self.book.close()
        self.clear_thumbs()
        self.book = book
        self.load_bookmarks(reset_query=True)
        modes = self.db.execute("SELECT manga, spread FROM reading_modes WHERE path=?",
                                (str(book.path),)).fetchone()
        self.manga, self.double = map(bool, modes or (0, 0))
        self.update_mode_buttons()
        self.thumbs.configure(scrollregion=(0, 0, 116, book.count * 140))
        row = self.db.execute("SELECT page FROM recent WHERE path=?", (str(book.path),)).fetchone()
        self.index = min(max(0, row[0]), book.count - 1) if row else 0
        self.welcome.pack_forget()
        self.open_button.pack(side="left", padx=2)
        self.focus_button.pack(side="right", padx=2)
        self.home_button.pack(side="right", padx=2)
        self.bottom.pack(side="bottom", fill="x")
        self.body.pack(expand=True, fill="both")
        self.title(f"{book.path.name} · B-Reader")
        self.canvas.focus_set()
        self.go(self.index if bookmark_page is None else bookmark_page, bookmark=bookmark_page is not None)

    def load_bookmarks(self, reset_query=False):
        rows = self.db.execute("SELECT page, name, tags FROM bookmarks WHERE path=? AND page < ? ORDER BY page",
                               (str(self.book.path), self.book.count))
        self.bookmark_names = {}
        self.bookmark_tags = {}
        for page, name, tags in rows:
            self.bookmark_names[page] = name
            self.bookmark_tags[page] = parse_tags(tags)
        self.comic_tags.set_options(self.bookmark_tags.values(), reset=reset_query)
        if reset_query and self.bookmark_query.get():
            self.bookmark_query.set("")
        else:
            self.filter_bookmarks()

    def filter_bookmarks(self, *_):
        query = search_text(self.bookmark_query.get().strip())
        tag = self.comic_tags.selected()
        self.visible_bookmarks = [page for page, name in self.bookmark_names.items()
                                  if query in search_text(name) and (not tag or tag in self.bookmark_tags[page])]
        self.mark_list.delete(0, "end")
        for page in self.visible_bookmarks:
            name = self.bookmark_names[page]
            label = f"{name} · Pág. {page + 1}" if name else f"Página {page + 1}"
            tags = "  ".join("#" + t for t in self.bookmark_tags[page].values())
            self.mark_list.insert("end", f"  {label}  {tags}".rstrip())
        total = len(self.bookmark_names)
        count = len(self.visible_bookmarks)
        status = f"Guardados ({total})"
        if query or tag:
            status = f"Resultados ({count} de {total})" if count else "Sin coincidencias"
        self.saved_label.configure(text=status)
        self.select_current_bookmark()

    def focus_bookmark_search(self):
        if self.book:
            if not self.bookmark_panel.winfo_manager():
                self.toggle_bookmarks()
            self.search_entry.focus_set()
            self.search_entry.selection_range(0, "end")
        else:
            self.library_entry.focus_set()
            self.library_entry.selection_range(0, "end")

    def toggle_bookmarks(self):
        if not self.book:
            return
        if self.bookmark_panel.winfo_manager():
            self.bookmark_panel.grid_remove()
            self.style_tool(self.bookmark_button, False)
        else:
            self.bookmark_panel.grid(row=1, column=3, sticky="ns")
            self.style_tool(self.bookmark_button, True)
            self.load_bookmarks()
            self.update_bookmark_controls()

    def update_bookmark_controls(self):
        if not self.bookmark_panel.winfo_manager():
            return
        for child in self.mark_controls.winfo_children():
            child.destroy()
        pages = self.pages()
        visual = pages[::-1] if self.manga else pages
        for side, page in enumerate(visual):
            marked = page in self.bookmark_names
            label = f"{'Quitar' if marked else 'Marcar'} pág. {page + 1}"
            if len(pages) > 1:
                label += " · izq." if side == 0 else " · der."
            button = self.button(self.mark_controls, label,
                                 lambda p=page, add=not marked: self.set_bookmark(p, add),
                                 marked, side="top")
            button.pack_configure(fill="x", pady=1)
        self.select_current_bookmark()

    def select_current_bookmark(self):
        self.mark_list.selection_clear(0, "end")
        if self.index in self.visible_bookmarks:
            row = self.visible_bookmarks.index(self.index)
            self.mark_list.selection_set(row)
            self.mark_list.activate(row)
            self.mark_list.see(row)
        self.update_rename_button()

    def update_rename_button(self):
        self.rename_button.configure(state="normal" if self.mark_list.curselection() else "disabled")

    def rename_bookmark(self, _event=None):
        selection = self.mark_list.curselection()
        if not selection:
            return
        page = self.visible_bookmarks[selection[0]]
        dialog = BookmarkDialog(self, page, self.bookmark_names[page], "Editar marcador",
                                ", ".join(self.bookmark_tags[page].values()))
        if dialog.result is not None:
            with self.db:
                self.db.execute("UPDATE bookmarks SET name=?, tags=? WHERE path=? AND page=?",
                                (*dialog.result, str(self.book.path), page))
            self.load_bookmarks()
            self.go(page, bookmark=True)
        return "break"

    def set_bookmark(self, page, add):
        params = (str(self.book.path), page)
        if add:
            dialog = BookmarkDialog(self, page, "", "Guardar marcador")
            if dialog.result is None:
                return
        with self.db:
            if add:
                self.db.execute("INSERT OR IGNORE INTO bookmarks(path,page,name,tags) VALUES(?,?,?,?)",
                                (*params, *dialog.result))
            else:
                self.db.execute("DELETE FROM bookmarks WHERE path=? AND page=?", params)
        self.load_bookmarks()
        self.update_bookmark_controls()

    def click_bookmark(self, event):
        row = self.mark_list.nearest(event.y)
        box = self.mark_list.bbox(row) if self.visible_bookmarks else None
        if box and box[1] <= event.y < box[1] + box[3]:
            self.go(self.visible_bookmarks[row], bookmark=True)

    def visit_selected_bookmark(self, _event):
        selection = self.mark_list.curselection()
        if selection:
            self.go(self.visible_bookmarks[selection[0]], bookmark=True)
        return "break"

    def pages(self):
        if not self.double or self.index == 0:
            return (self.index,)
        start = self.index - (self.index - 1) % 2
        return tuple(range(start, min(start + 2, self.book.count)))

    def turn_horizontal(self, direction):
        self.turn(-direction if self.manga else direction)

    def turn(self, direction):
        if self.book:
            pages = self.pages()
            self.go(pages[-1] + 1 if direction > 0 else pages[0] - 1)

    def toggle_double(self):
        if self.book:
            self.double = not self.double
            self.save_modes()

    def toggle_manga(self):
        if self.book:
            self.manga = not self.manga
            self.save_modes()

    def save_modes(self):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO reading_modes VALUES(?,?,?)",
                            (str(self.book.path), self.manga, self.double))
        self.update_mode_buttons()
        self.go(self.index)

    def update_mode_buttons(self):
        for button, active in ((self.double_button, self.double), (self.manga_button, self.manga)):
            self.style_tool(button, active)
        self.left_button.configure(text="‹ Siguiente" if self.manga else "‹ Anterior")
        self.right_button.configure(text="Anterior ›" if self.manga else "Siguiente ›")

    def toggle_thumbs(self):
        if not self.book:
            return
        self.show_thumbs = not self.show_thumbs
        self.style_tool(self.thumbs_button, self.show_thumbs)
        if self.show_thumbs:
            self.rail.grid(row=1, column=0, sticky="ns")
            self.reveal_thumb()
        else:
            self.rail.grid_remove()
            self.clear_thumbs()

    def clear_thumbs(self):
        if self.thumb_job:
            self.after_cancel(self.thumb_job)
            self.thumb_job = None
        self.thumbs.delete("all")
        self.thumb_images.clear()

    def scroll_thumbs(self, *args):
        self.thumbs.yview(*args)
        self.refresh_thumbs()

    def reveal_thumb(self):
        if not self.show_thumbs or not self.book:
            return
        y = self.index * 140
        top = self.thumbs.canvasy(0)
        if y < top or y + 140 > top + self.thumbs.winfo_height():
            self.thumbs.yview_moveto(y / (self.book.count * 140))
        self.refresh_thumbs()

    def refresh_thumbs(self):
        if self.thumb_job:
            self.after_cancel(self.thumb_job)
            self.thumb_job = None
        if not self.book or not self.show_thumbs:
            return
        top = int(self.thumbs.canvasy(0))
        visible = range(max(0, top // 140), min(self.book.count,
                        (top + self.thumbs.winfo_height()) // 140 + 1))
        self.thumbs.delete("all")
        self.thumb_images = {i: img for i, img in self.thumb_images.items() if i in visible}
        missing = []
        for i in visible:
            y = i * 140
            color = ACCENT if i in self.pages() else MUTED
            self.thumbs.create_rectangle(7, y+4, 109, y+136, fill=SURFACE,
                                         outline=color if i in self.pages() else PANEL)
            self.thumbs.create_text(58, y+124, text=str(i+1), fill=color)
            if i in self.thumb_images:
                self.paint_thumb(i)
            else:
                missing.append(i)
        if missing:
            self.thumb_job = self.after(35, self.load_thumb, iter(missing))

    def load_thumb(self, pending):
        self.thumb_job = None
        i = next(pending, None)
        if i is None:
            return
        try:
            image = self.book.thumbnail(i)
            self.thumb_images[i] = ImageTk.PhotoImage(image)
        except Exception:
            self.thumb_images[i] = None
        self.paint_thumb(i)
        self.thumb_job = self.after(8, self.load_thumb, pending)

    def paint_thumb(self, index):
        y = index * 140 + 60
        image = self.thumb_images[index]
        if image:
            self.thumbs.create_image(58, y, image=image)
        else:
            self.thumbs.create_text(58, y, text="Sin vista", fill=MUTED)

    def update_progress(self):
        self.progress.delete("all")
        if self.book:
            end = self.progress.winfo_width() * (self.pages()[-1] + 1) / self.book.count
            start, stop = (self.progress.winfo_width() - end, self.progress.winfo_width()) if self.manga else (0, end)
            self.progress.create_rectangle(start, 0, stop, 2, fill=ACCENT, outline="")

    def navigation(self):
        self.update_progress()
        count = self.book.count if self.book else 0
        pages = self.pages() if count else (0,)
        span = str(pages[0]+1) if len(pages) == 1 else f"{pages[0]+1}–{pages[-1]+1}"
        self.page_text.set(f"{span} / {count}" if count else "—")
        prev, following = (self.right_button, self.left_button) if self.manga else (self.left_button, self.right_button)
        prev.configure(state="normal" if pages[0] > 0 else "disabled")
        following.configure(state="normal" if pages[-1] + 1 < count else "disabled")
        self.page_button.configure(state="normal" if count else "disabled")

    def go(self, index, *, bookmark=False):
        if not self.book or not 0 <= index < self.book.count:
            return
        self.index = index
        self.reset_view = True
        self.focus_bookmark = bookmark
        self.update_bookmark_controls()
        self.navigation()
        self.reveal_thumb()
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
            pages = self.pages()
            gap = 6 if len(pages) == 2 else 0
            width = max(1, (w - 16 - gap) // len(pages))
            self.photo = [ImageTk.PhotoImage(self.book.render(i, width, max(1, h - 16),
                          self.fit_width, self.zoom)) for i in pages]
            content = sum(img.width() for img in self.photo) + gap
            area = max(w, content + 16), max(h, max(img.height() for img in self.photo) + 16)
            self.canvas.configure(scrollregion=(0, 0, *area))
            x = (area[0] - content) // 2
            if self.reset_view:
                offset = 1 if self.manga else 0
                if self.focus_bookmark and len(pages) == 2 and area[0] > w:
                    target = pages.index(self.index)
                    left_page = 1 if self.manga else 0
                    edge = x if target == left_page else x + self.photo[left_page].width() + gap
                    if self.manga:
                        edge += self.photo[target].width() - w + 8
                    else:
                        edge -= 8
                    offset = max(0, edge / area[0])
                self.canvas.xview_moveto(offset)
                self.canvas.yview_moveto(0)
                self.reset_view = False
            for img in reversed(self.photo) if self.manga else self.photo:
                self.canvas.create_image(x, area[1] // 2, anchor="w", image=img)
                x += img.width() + gap
        except Exception as exc:
            self.canvas.configure(scrollregion=(0, 0, w, h))
            self.canvas.create_text(w//2, h//2, fill=INK, width=max(100, w-60),
                                    text=f"No se pudo mostrar esta página.\n{exc}", justify="center")

    def quit_reader(self):
        self.clear_thumbs()
        if self.pending:
            self.after_cancel(self.pending)
        if self.book:
            self.book.close()
        self.db.close()
        self.destroy()


if __name__ == "__main__":
    import ctypes
    with suppress(OSError, AttributeError):
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BeatNiz.BReader")
    with suppress(OSError, AttributeError):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    app = Reader()
    if len(sys.argv) > 1:
        app.after(100, lambda: app.open_book(sys.argv[1]))
    app.mainloop()
