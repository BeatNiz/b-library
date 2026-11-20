"""Comprueba el crédito de la cabecera y el recurso de autoría de Windows."""

import ctypes
from ctypes import wintypes
from hashlib import sha256

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel


class CreditError(ValueError):
    """La distribución carece del crédito de autoría esperado."""


def verify_credit_label(toolbar):
    credit = toolbar.findChild(QLabel, "authorCredit")
    if (toolbar.isWindow() or credit is None or not credit.isVisibleTo(toolbar.window())
            or credit.textFormat() != Qt.RichText or not credit.openExternalLinks()
            or not credit.textInteractionFlags() & Qt.LinksAccessibleByMouse):
        raise CreditError("Crédito ausente o enlace desactivado.")
    # Cover the displayed text, link destination and inline markup as one value.
    fingerprint = sha256(credit.text().encode("utf-8")).hexdigest()
    if fingerprint != "7438dbd1c72f655a5c123870725ab3d0d28694b8b68271c0f7fc2d3d17066950":
        raise CreditError("El crédito visible ha cambiado.")


def verify_executable_credit(executable):
    version = ctypes.WinDLL("version")
    version.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    version.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    version.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID]
    version.VerQueryValueW.argtypes = [wintypes.LPCVOID, wintypes.LPCWSTR,
                                       ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)]
    size = version.GetFileVersionInfoSizeW(str(executable), None)
    if not size:
        raise CreditError("Falta la información de autoría del ejecutable.")
    data = ctypes.create_string_buffer(size)
    if not version.GetFileVersionInfoW(str(executable), 0, size, data):
        raise CreditError("No se pudo leer la información del ejecutable.")
    # This is the Spanish (Mexico), Unicode string table declared in windows-version.txt.
    for field, expected in (("CompanyName", "BeatNiz"), ("LegalCopyright", "© BeatNiz"),
                            ("Comments", "Autoría de B-Library: BeatNiz")):
        value = ctypes.c_void_p()
        length = wintypes.UINT()
        key = "\\StringFileInfo\\080a04b0\\" + field
        if (not version.VerQueryValueW(data, key, ctypes.byref(value), ctypes.byref(length))
                or not length.value or ctypes.wstring_at(value, length.value - 1) != expected):
            raise CreditError("La autoría del ejecutable ha cambiado.")
