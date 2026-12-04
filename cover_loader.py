"""Carga únicamente las portadas solicitadas por la vista visible."""

import json
from pathlib import Path
import sys

from PySide6.QtCore import QByteArray, QObject, QProcess, QTimer
from PySide6.QtGui import QIcon, QPixmap


class CoverLoader(QObject):
    def __init__(self, parent, database):
        super().__init__(parent)
        self.pending = {}
        self.active = None
        self.closed = False
        self.process = QProcess(self)
        self.process.setProgram(sys.executable)
        entry = "--cover-worker" if getattr(sys, "frozen", False) else str(Path(__file__).with_name("cover_worker.py"))
        self.process.setArguments([entry, str(Path(database).with_name("portadas.sqlite3"))])
        self.process.started.connect(self.send_next)
        self.process.readyReadStandardOutput.connect(self.receive)
        self.process.readyReadStandardError.connect(self.process.readAllStandardError)
        self.process.finished.connect(self.worker_stopped)
        self.process.errorOccurred.connect(self.worker_error)
        self.deadline = QTimer(self, singleShot=True, interval=30000)
        self.deadline.timeout.connect(self.process.kill)

    def request(self, owner, paths, deliver):
        if self.closed:
            return
        self.cancel(owner)
        self.pending.update(dict.fromkeys((owner, path, deliver) for path in paths))
        if self.active:
            self.pending.pop(self.active, None)
        if not self.pending:
            return
        if self.process.state() == QProcess.NotRunning:
            self.process.start()
        self.send_next()

    def cancel(self, owner):
        self.pending = {key: None for key in self.pending if key[0] is not owner}

    def send_next(self):
        if self.active or not self.pending or self.process.state() != QProcess.Running:
            return
        self.active = next(iter(self.pending))
        del self.pending[self.active]
        _, path, _ = self.active
        self.process.write(json.dumps(path).encode("ascii") + b"\n")
        self.deadline.start()

    def receive(self):
        while self.process.canReadLine():
            line = self.process.readLine()
            if self.active is None:
                continue
            self.deadline.stop()
            _, path, deliver = self.active
            self.active = None
            try:
                status, encoded = json.loads(bytes(line))
            except (ValueError, TypeError):
                status, encoded = "error", ""
            image = QPixmap()
            if status == "ok":
                image.loadFromData(QByteArray.fromBase64(encoded.encode("ascii")))
            deliver(path, QIcon(image) if not image.isNull() else QIcon(), status == "missing")
            self.send_next()

    def worker_stopped(self):
        self.deadline.stop()
        if self.active:
            _, path, deliver = self.active
            self.active = None
            deliver(path, QIcon(), False)
        if self.pending:
            self.process.start()

    def worker_error(self, error):
        if error == QProcess.FailedToStart:
            self.pending.clear()

    def close(self):
        self.closed = True
        self.pending.clear()
        self.active = None
        self.deadline.stop()
        if self.process.state() != QProcess.NotRunning:
            self.process.closeWriteChannel()
            if not self.process.waitForFinished(2000):
                self.process.kill()
                self.process.waitForFinished(3000)
