"""Live lettering preview with page-space resizing and screen-space handles."""

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen, QTransform
from PySide6.QtWidgets import QWidget

from lettering import draw_layer


class BalloonPreview(QWidget):
    resized = Signal()

    def __init__(self, background, above, rect):
        super().__init__()
        self.background = background
        self.above = above
        self.area = QRectF(*rect)
        self.page = QRectF(background.rect())
        self.layer = None
        self.edges = ()
        self.frame_area()
        self.setMinimumSize(235, 170)
        self.setMouseTracking(True)
        self.setAccessibleName("Vista previa del globo")
        self.setToolTip(
            "Arrastra un borde o una esquina para ajustar el área del texto."
        )

    def frame_area(self):
        dx, dy = max(24, self.area.width() / 2), max(24, self.area.height() / 2)
        self.frame = self.area.adjusted(-dx, -dy, dx, dy).intersected(self.page)
        if self.frame.isEmpty():
            self.frame = self.page

    def transform(self):
        scale = min(
            (self.width() - 12) / self.frame.width(),
            (self.height() - 12) / self.frame.height(),
        )
        transform = QTransform()
        transform.translate(self.width() / 2, self.height() / 2)
        transform.scale(scale, scale)
        transform.translate(-self.frame.center().x(), -self.frame.center().y())
        return transform

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.palette().base())
        transform = self.transform()
        painter.save()
        painter.setWorldTransform(transform)
        painter.setRenderHints(
            QPainter.Antialiasing
            | QPainter.TextAntialiasing
            | QPainter.SmoothPixmapTransform
        )
        painter.setClipRect(self.frame)
        painter.drawImage(self.frame, self.background, self.frame)
        if self.layer:
            draw_layer(painter, self.layer, self.fit)
        for layer in self.above:
            draw_layer(painter, layer)
        painter.restore()
        outline = transform.mapRect(self.area)
        color = self.palette().highlight().color()
        painter.setPen(QPen(color, 1, Qt.DashLine))
        painter.drawRect(outline)
        for point in (
            outline.topLeft(),
            outline.topRight(),
            outline.bottomLeft(),
            outline.bottomRight(),
        ):
            painter.fillRect(QRectF(point.x() - 3, point.y() - 3, 6, 6), color)
        painter.end()

    def hit(self, pos):
        rect = self.transform().mapRect(self.area)
        if not rect.adjusted(-7, -7, 7, 7).contains(pos):
            return ()
        edges = []
        for low, high, coordinate, first, last in (
            (rect.left(), rect.right(), pos.x(), "left", "right"),
            (rect.top(), rect.bottom(), pos.y(), "top", "bottom"),
        ):
            if min(abs(coordinate - low), abs(coordinate - high)) <= 7:
                edges.append(
                    first if abs(coordinate - low) <= abs(coordinate - high) else last
                )
        return tuple(edges)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.edges = self.hit(event.position())

    def mouseMoveEvent(self, event):
        if not self.edges:
            edges = self.hit(event.position())
            if len(edges) == 2:
                cursor = (
                    Qt.SizeFDiagCursor
                    if edges in (("left", "top"), ("right", "bottom"))
                    else Qt.SizeBDiagCursor
                )
            else:
                cursor = (
                    Qt.SizeHorCursor
                    if edges in (("left",), ("right",))
                    else Qt.SizeVerCursor if edges else Qt.ArrowCursor
                )
            self.setCursor(cursor)
            return
        p = self.transform().inverted()[0].map(event.position())
        r = self.area
        if "left" in self.edges:
            r.setLeft(max(0, min(p.x(), r.right() - 2)))
        if "right" in self.edges:
            r.setRight(min(self.page.right(), max(p.x(), r.left() + 2)))
        if "top" in self.edges:
            r.setTop(max(0, min(p.y(), r.bottom() - 2)))
        if "bottom" in self.edges:
            r.setBottom(min(self.page.bottom(), max(p.y(), r.top() + 2)))
        self.resized.emit()

    def mouseReleaseEvent(self, event):
        if self.edges and event.button() == Qt.LeftButton:
            self.mouseMoveEvent(event)
            self.edges = ()
            self.frame_area()
            self.update()
