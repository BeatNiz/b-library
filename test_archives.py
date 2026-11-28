from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from PIL import Image
from py7zr import SevenZipFile

from archives import extract_archive
from conversion import convert


class ArchiveTests(unittest.TestCase):
    def test_three_formats_and_existing_destination(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "Serie").mkdir()
            (root / "Serie" / "original").touch()
            image = root / "Página.jpg"
            Image.new("RGB", (16, 16), "blue").save(image)
            seven = root / "Serie.7z"
            with SevenZipFile(seven, "w") as archive:
                archive.write(image, "Volumen/Página.jpg")
            cbz, cbr = root / "Serie.cbz", root / "Serie.cbr"
            convert([image], cbz)
            convert([image], cbr)
            compressed = [(cbz.rename(root / "Serie.zip"), "000001.jpg"),
                          (cbr.rename(root / "Serie.rar"), "000001.jpg"),
                          (seven, "Volumen/Página.jpg")]
            for index, (source, member) in enumerate(compressed, start=2):
                with self.subTest(format=source.suffix):
                    output = extract_archive(source, root)
                    self.assertEqual(output.name, f"Serie ({index})")
                    self.assertTrue(source.is_file())
                    with Image.open(output / member) as extracted:
                        self.assertEqual(extracted.size, (16, 16))
            self.assertTrue((root / "Serie" / "original").is_file())

    def test_rejected_member_leaves_no_partial_output(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "inválido.zip"
            with ZipFile(path, "w") as archive:
                archive.writestr("primero.cbr", b"ok")
                archive.writestr("../afuera.cbr", b"bad")
            with self.assertRaises(ValueError):
                extract_archive(path, root)
            self.assertEqual(list(root.iterdir()), [path])
