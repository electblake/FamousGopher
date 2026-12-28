"""A selectable scene of people, titles and their cast relationships."""
from collections import defaultdict
from math import cos, hypot, sin, sqrt

from PySide6.QtCore import QEvent, QPointF, QRectF, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QGraphicsItem, QGraphicsPathItem, QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView, QMenu,
)


CONTROLS = {
    "depth": ("Depth", 0, 12, 0),
    "connection_limit": ("Connections per node", 0, 100, 12),
    "center": ("Center force", 0, 100, 12),
    "repulsion": ("Node repulsion", 0, 200, 85),
    "strength": ("Link strength", 0, 100, 45),
    "distance": ("Link distance", 45, 400, 145),
    "size": ("Node size", 8, 40, 18),
}
DEFAULTS = {key: limits[-1] for key, limits in CONTROLS.items()}
NODE_COLORS = {
    "person": "#418dc7",
    "movie": "#df994f",
    "tvSeries": "#a985d9",
}
NODE_TYPES = {"person": "person", "movie": "movie", "tvMovie": "movie",
              "tvSeries": "tvSeries", "tvMiniSeries": "tvSeries"}


class Node(QGraphicsPathItem):
    def __init__(self, key, kind):
        super().__init__()
        self.key = key
        self.kind = kind
        self.velocity = QPointF()
        self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.label = QGraphicsSimpleTextItem(self)
        self.label.setAcceptedMouseButtons(Qt.NoButton)

    def describe(self, name, description, kind):
        self.kind = kind
        metrics = QFontMetrics(self.label.font())
        self.label.setText(metrics.elidedText(name, Qt.ElideRight, 164))
        self.setToolTip(description)

    def resize(self, size):
        bounds = QRectF(-size / 2, -size / 2, size, size)
        path = QPainterPath()
        shape = NODE_TYPES[self.kind]
        if shape == "person":
            path.addEllipse(bounds)
        elif shape == "tvSeries":
            side = size / 2
            path.moveTo(-side, 0)
            path.lineTo(-side / 2, -side)
            path.lineTo(side / 2, -side)
            path.lineTo(side, 0)
            path.lineTo(side / 2, side)
            path.lineTo(-side / 2, side)
            path.closeSubpath()
        else:
            path.addRoundedRect(bounds, 3, 3)
        self.setPath(path)
        width = self.label.boundingRect().width()
        self.label.setPos(-width / 2, size / 2 + 4)

    def restyle(self, palette, preview=False):
        color = QColor(NODE_COLORS[NODE_TYPES[self.kind]])
        self.setBrush(color)
        self.label.setBrush(palette.text())
        self.setZValue(2 if self.isSelected() else 1)
        outline = QPen(palette.text().color(), 2.5) if self.isSelected() else QPen(color.darker(135), 1)
        if preview:
            outline.setStyle(Qt.DashLine)
        self.setPen(outline)

    def paint(self, painter, option, widget=None):
        painter.setBrush(self.brush())
        painter.setPen(self.pen())
        painter.drawPath(self.path())


class GraphView(QGraphicsView):
    focused = Signal(object)
    removal_requested = Signal(tuple)
    isolation_requested = Signal(tuple)
    search_requested = Signal(tuple)
    links_requested = Signal(tuple)
    source_requested = Signal(tuple)
    explore_requested = Signal(tuple)
    add_requested = Signal(tuple)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setSceneRect(-100_000, -100_000, 200_000, 200_000)
        self.setRenderHint(QPainter.Antialiasing)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nodes = {}
        self.preview_nodes = set()
        self.edges = {}
        self.degrees = {}
        self.options = DEFAULTS.copy()
        self.anchor = None
        self.pan_position = None
        self.steps_left = 0
        self.clock = QTimer(self, interval=16)
        self.clock.timeout.connect(self.step)
        self.scene().selectionChanged.connect(self.selection_changed)
        self.setBackgroundBrush(self.palette().base())
        self.centerOn(QPointF())

    def edge_pen(self, active=False):
        base = self.palette().base().color()
        text = self.palette().text().color()
        weight = .75 if active else .35
        color = QColor.fromRgbF(
            (1 - weight) * base.redF() + weight * text.redF(),
            (1 - weight) * base.greenF() + weight * text.greenF(),
            (1 - weight) * base.blueF() + weight * text.blueF(),
        )
        return QPen(color, 2 if active else 1.5)

    def refresh(self, descriptions, edges, focus=None):
        scene = self.scene()
        changed = self.nodes.keys() != descriptions.keys() or self.edges.keys() != edges
        for key in self.edges.keys() - edges:
            scene.removeItem(self.edges.pop(key))
        with QSignalBlocker(scene):
            for key in self.nodes.keys() - descriptions.keys():
                scene.removeItem(self.nodes.pop(key))

        adjacent = defaultdict(list)
        for a, b in edges:
            adjacent[a].append(b)
            adjacent[b].append(a)
        self.degrees = {key: len(neighbors) for key, neighbors in adjacent.items()}
        missing = descriptions.keys() - self.nodes.keys()
        if focus in missing:
            self.add_node(focus, descriptions[focus][2], self.mapToScene(self.viewport().rect().center()))
            missing.remove(focus)
        center = self.nodes[self.anchor].pos() if self.anchor in self.nodes else QPointF()
        for index, key in enumerate(sorted(missing)):
            neighbors = [self.nodes[neighbor].pos() for neighbor in adjacent[key]
                         if neighbor in self.nodes and neighbor not in missing]
            origin = sum(neighbors, QPointF()) / len(neighbors) if neighbors else center
            angle = index * 2.399963
            radius = self.options["distance"] * (.45 + .28 * sqrt(index + 1))
            self.add_node(key, descriptions[key][2], origin + QPointF(cos(angle), sin(angle)) * radius)
        for key, (name, description, kind) in descriptions.items():
            node = self.nodes[key]
            node.describe(name, description, kind)
            node.resize(self.node_size(key))

        pen = self.edge_pen()
        for key in edges - self.edges.keys():
            edge = scene.addLine(0, 0, 0, 0, pen)
            edge.setAcceptedMouseButtons(Qt.NoButton)
            self.edges[key] = edge
        self.update_edges()
        if focus is not None:
            self.focus_node(focus)
        else:
            self.selection_changed()
        if changed or focus is not None:
            self.wake()

    def add_node(self, key, kind, position):
        node = Node(key, kind)
        node.setPos(position)
        self.scene().addItem(node)
        self.nodes[key] = node
        node.restyle(self.palette())

    def selection_changed(self):
        selected = self.scene().selectedItems()
        previous = self.anchor
        self.anchor = selected[0].key if selected else None
        nearby = {self.anchor}
        for (a, b), edge in self.edges.items():
            active = self.anchor in (a, b)
            edge.setPen(self.edge_pen(active))
            edge.setOpacity(1 if active or self.anchor is None else .28)
            if active:
                nearby.update((a, b))
        for key, node in self.nodes.items():
            node.restyle(self.palette(), key in self.preview_nodes)
            node.setOpacity(1 if key in nearby or self.anchor is None else .42)
        if previous != self.anchor:
            self.focused.emit(self.anchor)

    def select_node(self, key):
        previous = self.anchor
        with QSignalBlocker(self.scene()):
            self.scene().clearSelection()
            self.nodes[key].setSelected(True)
        self.selection_changed()
        if previous == key:
            self.focused.emit(key)

    def focus_node(self, key):
        self.select_node(key)
        self.centerOn(self.nodes[key])

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.PaletteChange:
            self.setBackgroundBrush(self.palette().base())
            self.selection_changed()

    def set_option(self, key, value):
        self.options[key] = value
        if key == "size":
            for node_key, node in self.nodes.items():
                node.resize(self.node_size(node_key))
        self.wake()

    def node_size(self, key):
        return self.options["size"] * sqrt(1 + self.degrees.get(key, 0) / 3)

    def wake(self):
        self.steps_left = 300
        if self.isVisible() and self.nodes:
            self.clock.start()

    def showEvent(self, event):
        super().showEvent(event)
        if self.steps_left and self.nodes:
            self.clock.start()

    def hideEvent(self, event):
        self.clock.stop()
        super().hideEvent(event)

    def mousePressEvent(self, event):
        point = event.position().toPoint()
        item = self.itemAt(point)
        if item is not None and not isinstance(item, Node):
            item = item.parentItem()
        if event.button() == Qt.LeftButton and isinstance(item, Node):
            self.select_node(item.key)
            self.explore_requested.emit(item.key)
            event.accept()
        elif event.button() in (Qt.LeftButton, Qt.MiddleButton):
            self.pan_position = point
            self.viewport().setCursor(Qt.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        item = self.itemAt(event.pos())
        if item is not None and not isinstance(item, Node):
            item = item.parentItem()
        if not isinstance(item, Node):
            return
        key = item.key
        menu = QMenu(self)
        menu.addAction("Search", lambda: self.search_requested.emit(key))
        if key[0] == "person":
            menu.addAction("Links…", lambda: self.links_requested.emit(key))
        elif key[0] == "title" and key[1].startswith(("tmdb:", "tt")):
            menu.addAction("Open source", lambda: self.source_requested.emit(key))
        if key in self.preview_nodes:
            menu.addAction("Add to Graph", lambda: self.add_requested.emit(key))
        menu.addSeparator()
        menu.addAction("Focus", lambda: self.explore_node(key))
        menu.addAction("Isolate", lambda: self.isolation_requested.emit(key))
        menu.addAction("Remove from Graph", lambda: self.removal_requested.emit(key))
        menu.exec(event.globalPos())
        event.accept()

    def explore_node(self, key):
        self.focus_node(key)
        self.explore_requested.emit(key)

    def mouseMoveEvent(self, event):
        if self.pan_position is None:
            super().mouseMoveEvent(event)
            return
        point = event.position().toPoint()
        delta = self.pan_position - point
        horizontal, vertical = self.horizontalScrollBar(), self.verticalScrollBar()
        horizontal.setValue(horizontal.value() + delta.x())
        vertical.setValue(vertical.value() + delta.y())
        self.pan_position = point
        event.accept()

    def mouseReleaseEvent(self, event):
        if self.pan_position is None:
            super().mouseReleaseEvent(event)
        else:
            self.pan_position = None
            self.viewport().unsetCursor()
            event.accept()

    def wheelEvent(self, event):
        amount = event.angleDelta().y()
        if amount:
            self.zoom(1.18 ** (amount / 120))
        event.accept()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Plus, Qt.Key_Equal, Qt.Key_Minus):
            self.zoom(1 / 1.18 if event.key() == Qt.Key_Minus else 1.18)
            event.accept()
        else:
            super().keyPressEvent(event)

    def zoom(self, factor):
        current = self.transform().m11()
        scale = min(3, max(.13, current * factor)) / current
        self.scale(scale, scale)

    def update_edges(self):
        for (a, b), edge in self.edges.items():
            start, end = self.nodes[a].pos(), self.nodes[b].pos()
            edge.setLine(start.x(), start.y(), end.x(), end.y())

    def step(self):
        gap = self.options["distance"]
        center = self.nodes[self.anchor].pos() if self.anchor is not None else QPointF()
        nodes = list(self.nodes.values())
        positions = [node.pos() for node in nodes]
        index = {node.key: i for i, node in enumerate(nodes)}
        pull = self.options["center"] * .0008
        forces = [(center - point) * pull for point in positions]
        self.repel(positions, forces, gap * 2)

        spring = self.options["strength"] * .0011
        for a, b in self.edges:
            i, j = index[a], index[b]
            delta = positions[j] - positions[i]
            distance = hypot(delta.x(), delta.y())
            if distance:
                force = delta * (spring * (distance - gap) / distance)
                forces[i] += force
                forces[j] -= force

        largest_step = 0
        for node, point, force in zip(nodes, positions, forces):
            if node.key == self.anchor:
                node.velocity = QPointF()
                continue
            velocity = (node.velocity + force) * .66
            speed = hypot(velocity.x(), velocity.y())
            node.velocity = velocity * (22 / speed) if speed > 22 else velocity
            node.setPos(point + node.velocity)
            largest_step = max(largest_step, speed)

        self.update_edges()
        self.steps_left -= 1
        if not self.steps_left or largest_step < .09:
            self.steps_left = 0
            self.clock.stop()

    def repel(self, positions, forces, reach):
        cells = defaultdict(list)
        power = self.options["repulsion"] * 390
        for i, point in enumerate(positions):
            x, y = int(point.x() // reach), int(point.y() // reach)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for j in cells.get((x + dx, y + dy), ()):
                        delta = point - positions[j]
                        distance = hypot(delta.x(), delta.y())
                        if distance < reach:
                            direction = delta / distance if distance else QPointF(1, 0)
                            push = power * (1 - distance / reach) / max(24, distance) ** 2
                            force = direction * push
                            forces[i] += force
                            forces[j] -= force
            cells[x, y].append(i)
