"""OCR controls for PE. Only a finished worker result is offered to the editor."""
import json
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, QTimer
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
    QProgressBar, QPushButton, QVBoxLayout,
)
from pdf_document import page_range


class OcrOptions(QDialog):
    def __init__(self, languages, selected, count, parent):
        super().__init__(parent)
        self.selected, self.count = selected, count
        self.setWindowTitle("Reconocer texto · OCR local")
        form = QFormLayout(self)
        self.language = QComboBox()
        for name, code in languages:
            self.language.addItem(f"{name} ({code})", code)
        form.addRow("Idioma del documento", self.language)
        self.scope = QComboBox()
        self.scope.addItems(["Todas las páginas", "Selección actual", "Rango…"])
        if len(selected) > 1:
            self.scope.setCurrentIndex(1)
        form.addRow("Procesar", self.scope)
        self.ranges = QLineEdit()
        self.ranges.setPlaceholderText("Ejemplo: 1,3-5")
        form.addRow(self.ranges)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        form.addRow(self.hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.start = buttons.button(QDialogButtonBox.Ok)
        self.start.setText("Reconocer")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.scope.currentIndexChanged.connect(self.validate)
        self.ranges.textChanged.connect(self.validate)
        self.validate()

    def pages(self):
        if self.scope.currentIndex() == 2:
            return page_range(self.ranges.text(), self.count)
        return self.selected if self.scope.currentIndex() == 1 else range(self.count)

    def validate(self):
        self.ranges.setVisible(self.scope.currentIndex() == 2)
        try:
            count = len(self.pages())
            self.hint.setText(f"{count} página(s). Se omitirán las que ya tengan texto seleccionable.")
            self.start.setEnabled(True)
        except ValueError as exc:
            self.hint.setText(str(exc))
            self.start.setEnabled(False)


class OcrProgress(QDialog):
    def __init__(self, request, parent):
        super().__init__(parent)
        self.request = request
        self.summary = None
        self.error = ""
        self.cancelled = False
        self.setWindowTitle("Reconocimiento local")
        layout = QVBoxLayout(self)
        self.label = QLabel("Iniciando el reconocimiento…")
        layout.addWidget(self.label)
        self.bar = QProgressBar()
        self.bar.setRange(0, len(request["pages"]))
        layout.addWidget(self.bar)
        cancel = QPushButton("Cancelar OCR")
        cancel.clicked.connect(self.reject)
        layout.addWidget(cancel)
        self.worker = QProcess(self)
        self.worker.setProgram(sys.executable)
        self.worker.setArguments(["--ocr-worker"] if getattr(sys, "frozen", False)
                                 else [str(Path(__file__).with_name("pdf_ocr_worker.py"))])
        self.worker.started.connect(self.send_request)
        self.worker.readyReadStandardOutput.connect(self.receive)
        self.worker.finished.connect(self.finished_work)
        self.worker.errorOccurred.connect(self.failed)
        QTimer.singleShot(0, self, self.launch)

    def launch(self):
        if not self.cancelled:
            self.worker.start()

    def send_request(self):
        self.worker.write(json.dumps(self.request).encode("ascii") + b"\n")
        self.worker.closeWriteChannel()

    def receive(self):
        while self.worker.canReadLine():
            try:
                event = json.loads(bytes(self.worker.readLine()))
            except ValueError:
                self.error = "El motor OCR devolvió una respuesta incompleta."
                continue
            if "progress" in event:
                self.bar.setValue(event["progress"])
                phase = "Añadiendo texto" if event["progress"] == self.bar.maximum() else "Reconociendo"
                self.label.setText(f"{phase} · Página {event['page']}")
            elif "error" in event:
                self.error = event["error"]
            elif "changed" in event:
                self.summary = event

    def failed(self, error):
        if error == QProcess.FailedToStart:
            self.error = self.worker.errorString()
            self.done(QDialog.Rejected)

    def finished_work(self, code, status):
        self.receive()
        if self.cancelled:
            return
        if code == 0 and status == QProcess.NormalExit and self.summary and not self.error:
            self.accept()
        else:
            self.error = self.error or "El motor OCR se cerró antes de terminar."
            self.done(QDialog.Rejected)

    def reject(self):
        self.cancelled = True
        if self.worker.state() != QProcess.NotRunning:
            self.worker.kill()
            self.worker.waitForFinished(-1)
        super().reject()
