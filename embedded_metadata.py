"""Read bibliographic descriptions without rendering pages or extracting to disk."""
from contextlib import closing
from datetime import date
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

LIMIT = 4 * 1024 * 1024


def element(data):
    if len(data) > LIMIT:
        raise ValueError("Metadatos demasiado grandes")
    return ET.fromstring(data)


def value(root, tag):
    return "; ".join(dict.fromkeys(
        text for child in root.findall(tag)
        if (text := " ".join("".join(child.itertext()).split()))
    ))


def comic(path):
    from books import SevenZipPages, TarPages, find_unrar
    if path.suffix.lower() == ".cbr":
        import rarfile
        if tool := find_unrar():
            rarfile.UNRAR_TOOL = tool
        archive = rarfile.RarFile(path)
    else:
        archive = {".cb7": SevenZipPages, ".cbt": TarPages, ".cbz": ZipFile}[path.suffix.lower()](path)
    with closing(archive):
        entry = next((item for item in archive.infolist()
                      if Path(item.filename).name.casefold() == "comicinfo.xml" and item.file_size <= LIMIT), None)
        if entry is None:
            return {}
        with archive.open(entry) as stream:
            root = element(stream.read(LIMIT + 1))
    fields = {key: value(root, tag) for key, tag in (
        ("title", "Title"), ("series_title", "Series"), ("volume", "Number"),
        ("authors", "Writer"), ("artists", "Penciller"), ("publisher", "Publisher"),
        ("language", "LanguageISO"), ("notes", "Summary"))}
    fields["work_type"] = "Manga" if value(root, "Manga").lower().startswith("yes") else "Cómic"
    parts = []
    for tag in ("Year", "Month", "Day"):
        part = value(root, tag)
        if not part.isdecimal():
            break
        parts.append(part.zfill(2))
    fields["publication_date"] = "-".join(parts)
    return fields


def epub(path):
    with ZipFile(path) as archive:
        def xml(name):
            with archive.open(name) as stream:
                return element(stream.read(LIMIT + 1))
        container = xml("META-INF/container.xml")
        package = container.find(".//{*}rootfile").get("full-path")
        meta = xml(package).find("{*}metadata")
    fields = {key: value(meta, "{*}" + tag) for key, tag in (
        ("title", "title"), ("authors", "creator"), ("publisher", "publisher"),
        ("publication_date", "date"), ("language", "language"), ("notes", "description"))}
    for node in meta.findall("{*}identifier"):
        identifier = (node.text or "").strip()
        scheme = next((v for k, v in node.attrib.items() if k.rsplit("}", 1)[-1] == "scheme"), "")
        if identifier.lower().startswith("urn:isbn:") or scheme.lower() == "isbn":
            fields["isbn"] = identifier.split(":")[-1]
            break
    tags = meta.findall("{*}meta")
    for tag in tags:
        if tag.get("name") == "calibre:series":
            fields["series_title"] = tag.get("content", "")
        elif tag.get("name") == "calibre:series_index":
            fields["volume"] = tag.get("content", "")
    for tag in tags:
        if tag.get("property") == "belongs-to-collection":
            ref = "#" + tag.get("id", "")
            attrs = {m.get("property"): m.text for m in tags if m.get("refines") == ref}
            if attrs.get("collection-type") in (None, "series"):
                fields["series_title"] = tag.text or ""
                fields["volume"] = attrs.get("group-position") or fields.get("volume", "")
                break
    fields["work_type"] = "Libro"
    return fields


def fb2(path):
    parser = ET.XMLPullParser(events=("end",))
    with path.open("rb") as stream:
        for _ in range(LIMIT // 16384):
            block = stream.read(16384)
            if not block:
                break
            parser.feed(block)
            for _, node in parser.read_events():
                if node.tag.rsplit("}", 1)[-1] == "description":
                    info = node.find("{*}title-info")
                    pub = node.find("{*}publish-info")
                    series = info.find("{*}sequence")
                    when = info.find("{*}date")
                    authors = [" ".join(value(a, "{*}" + part) for part in
                               ("first-name", "middle-name", "last-name")).split()
                               for a in info.findall("{*}author")]
                    return dict(title=value(info, "{*}book-title"), work_type="Libro",
                                authors="; ".join(" ".join(a) for a in authors if a),
                                publisher=value(pub, "{*}publisher") if pub is not None else "",
                                isbn=value(pub, "{*}isbn") if pub is not None else "",
                                publication_date=(value(pub, "{*}year") if pub is not None else "") or
                                    (when.get("value") or when.text or "" if when is not None else ""),
                                language=value(info, "{*}lang"), notes=value(info, "{*}annotation"),
                                series_title=series.get("name", "") if series is not None else "",
                                volume=series.get("number", "") if series is not None else "")
    return {}


def read_fields(path):
    suffix = path.suffix.lower()
    reader = {".epub": epub, ".fb2": fb2, ".cbz": comic, ".cbr": comic,
              ".cb7": comic, ".cbt": comic}.get(suffix)
    if not reader:
        return {}
    try:
        fields = reader(path)
        raw = fields.pop("publication_date", "")
        match = re.fullmatch(r"(\d{4}(?:-\d{2}(?:-\d{2})?)?)(?:T.*)?", raw)
        if match:
            stamp = match[1]
            try:
                date.fromisoformat(stamp + {4: "-01-01", 7: "-01", 10: ""}[len(stamp)])
                fields["publication_date"] = stamp
            except ValueError:
                pass
        return {k: v.strip() for k, v in fields.items() if v and v.strip()}
    except Exception:
        # Missing, unsupported or damaged metadata must never prevent adding a book.
        return {}
