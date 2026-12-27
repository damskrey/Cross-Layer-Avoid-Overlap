import os
from functools import partial

from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QListWidget,
                                 QListWidgetItem, QMenu, QToolButton, QVBoxLayout)
try:  # Qt6
    from qgis.PyQt.QtGui import QAction, QActionGroup
except ImportError:  # Qt5
    from qgis.PyQt.QtWidgets import QAction, QActionGroup

from qgis.core import (Qgis, QgsFeatureRequest, QgsGeometry, QgsProject, QgsSettings,
                       QgsVectorLayer, QgsVectorLayerUtils, QgsWkbTypes)

TITLE = "Cross-Layer Avoid Overlap"
KEY = "cross_layer_avoid_overlap"
MIN_AREA_RATIO = 1e-9  # smaller intersections are treated as touching only


def is_polygon_layer(layer):
    return (isinstance(layer, QgsVectorLayer) and layer.isValid()
            and layer.geometryType() == Qgis.GeometryType.Polygon)


class CrossLayerAvoidOverlap:
    def __init__(self, iface):
        self.iface = iface
        self.connections = {}  # layer_id -> [(signal, slot)]
        self.pending = {}      # layer_id -> {fid: is_new}
        self.busy = False

    # ---------- GUI ----------
    def initGui(self):
        icon = QIcon(os.path.join(os.path.dirname(__file__), "icon.svg"))
        win = self.iface.mainWindow()

        self.action = QAction(icon, TITLE, win)
        self.action.setCheckable(True)
        self.action.setChecked(QgsSettings().value(KEY + "/enabled", True, type=bool))
        self.action.toggled.connect(lambda v: QgsSettings().setValue(KEY + "/enabled", v))

        self.menu = QMenu(win)
        group = QActionGroup(self.menu)
        self.act_visible = QAction("All visible polygon layers (checked)", group)
        self.act_manual = QAction("Selected layers only", group)
        for a in (self.act_visible, self.act_manual):
            a.setCheckable(True)
            self.menu.addAction(a)
        self.act_visible.setChecked(True)
        self.menu.addSeparator()
        self.act_choose = QAction("Select layers…", self.menu)
        self.act_choose.triggered.connect(self.choose_layers)
        self.menu.addAction(self.act_choose)

        self.button = QToolButton()
        self.button.setDefaultAction(self.action)
        self.button.setMenu(self.menu)
        self.button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.toolbar_action = self.iface.addToolBarWidget(self.button)
        self.iface.addPluginToVectorMenu(TITLE, self.action)
        self.iface.addPluginToVectorMenu(TITLE, self.act_choose)

        project = QgsProject.instance()
        project.layersAdded.connect(self.watch_layers)
        project.layersWillBeRemoved.connect(self.unwatch_layers)
        project.readProject.connect(self.load_mode)
        project.cleared.connect(self.load_mode)
        self.act_manual.toggled.connect(self.save_mode)
        self.watch_layers(project.mapLayers().values())
        self.load_mode()

    def unload(self):
        project = QgsProject.instance()
        project.layersAdded.disconnect(self.watch_layers)
        project.layersWillBeRemoved.disconnect(self.unwatch_layers)
        project.readProject.disconnect(self.load_mode)
        project.cleared.disconnect(self.load_mode)
        self.unwatch_layers(list(self.connections))
        self.iface.removePluginVectorMenu(TITLE, self.action)
        self.iface.removePluginVectorMenu(TITLE, self.act_choose)
        self.iface.removeToolBarIcon(self.toolbar_action)
        self.button.deleteLater()

    def load_mode(self, *args):
        manual, _ = QgsProject.instance().readBoolEntry(KEY, "/manual", False)
        (self.act_manual if manual else self.act_visible).setChecked(True)

    def save_mode(self, manual):
        QgsProject.instance().writeEntry(KEY, "/manual", manual)

    def choose_layers(self):
        project = QgsProject.instance()
        saved, _ = project.readListEntry(KEY, "/layers", [])
        dlg = QDialog(self.iface.mainWindow())
        dlg.setWindowTitle(TITLE)
        box = QVBoxLayout(dlg)
        box.addWidget(QLabel("Layers that must not be overlapped:"))
        lst = QListWidget()
        for layer in project.mapLayers().values():
            if is_polygon_layer(layer):
                item = QListWidgetItem(layer.name(), lst)
                item.setData(Qt.ItemDataRole.UserRole, layer.id())
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if layer.id() in saved
                                   else Qt.CheckState.Unchecked)
        box.addWidget(lst)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        box.addWidget(buttons)
        if dlg.exec():
            ids = [lst.item(i).data(Qt.ItemDataRole.UserRole) for i in range(lst.count())
                   if lst.item(i).checkState() == Qt.CheckState.Checked]
            project.writeEntry(KEY, "/layers", ids)
            self.act_manual.setChecked(True)
        dlg.deleteLater()

    # ---------- Layer signals ----------
    def watch_layers(self, layers):
        for layer in layers:
            if not is_polygon_layer(layer) or layer.id() in self.connections:
                continue
            lid = layer.id()
            pairs = [
                (layer.editCommandStarted, partial(self.command_started, lid)),
                (layer.featureAdded, partial(self.feature_added, lid)),
                (layer.geometryChanged, partial(self.geometry_changed, lid)),
                (layer.editCommandEnded, partial(self.command_ended, lid)),
                (layer.editCommandDestroyed, partial(self.command_destroyed, lid)),
            ]
            for signal, slot in pairs:
                signal.connect(slot)
            self.connections[lid] = pairs

    def unwatch_layers(self, layer_ids):
        for lid in layer_ids:
            for signal, slot in self.connections.pop(lid, []):
                try:
                    signal.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass
            self.pending.pop(lid, None)

    # Only user edits use an edit command; undo/redo does not,
    # so Ctrl+Z never triggers clipping again.
    def command_started(self, lid, *args):
        if not self.busy and self.action.isChecked():
            self.pending[lid] = {}

    def feature_added(self, lid, fid):
        if not self.busy and lid in self.pending:
            self.pending[lid][fid] = True

    def geometry_changed(self, lid, fid, geometry):
        if not self.busy and lid in self.pending:
            self.pending[lid].setdefault(fid, False)

    def command_destroyed(self, lid, *args):
        if not self.busy:
            self.pending.pop(lid, None)

    def command_ended(self, lid, *args):
        if self.busy:
            return
        changes = self.pending.pop(lid, None)
        if changes:
            QTimer.singleShot(0, partial(self.process, lid, changes))

    # ---------- Clipping ----------
    def reference_layers(self, target):
        project = QgsProject.instance()
        refs = [target]
        saved, _ = project.readListEntry(KEY, "/layers", [])
        root = project.layerTreeRoot()
        for layer in project.mapLayers().values():
            if layer.id() == target.id() or not is_polygon_layer(layer):
                continue
            if self.act_manual.isChecked():
                use = layer.id() in saved
            else:
                node = root.findLayer(layer.id())
                use = node is not None and node.isVisible()
            if use:
                refs.append(layer)
        return refs

    def obstacles(self, target, fid, geom):
        found = []
        context = QgsProject.instance().transformContext()
        for layer in self.reference_layers(target):
            request = QgsFeatureRequest().setNoAttributes()
            request.setDestinationCrs(target.crs(), context)
            request.setFilterRect(geom.boundingBox())
            for feat in layer.getFeatures(request):
                if layer.id() == target.id() and feat.id() == fid:
                    continue
                other = feat.geometry()
                if other.isEmpty() or not other.intersects(geom):
                    continue
                if not other.isGeosValid():
                    other = other.makeValid()
                found.append(other)
        return found

    def clip(self, target, fid, geom):
        """Return None if there is no overlap, else the remaining polygon parts."""
        others = self.obstacles(target, fid, geom)
        if not others:
            return None
        if not geom.isGeosValid():
            geom = geom.makeValid()
        union = QgsGeometry.unaryUnion(others)
        common = geom.intersection(union)
        if common.isEmpty() or common.area() <= geom.area() * MIN_AREA_RATIO:
            return None
        rest = geom.difference(union)
        if rest.isNull():
            raise ValueError("difference operation failed, check geometry validity")
        return [p for p in rest.asGeometryCollection()
                if p.type() == Qgis.GeometryType.Polygon and p.area() > 0]

    def process(self, lid, changes):
        layer = QgsProject.instance().mapLayer(lid)
        if layer is None or not layer.isEditable():
            return
        self.busy = True
        started = False
        try:
            for fid, is_new in changes.items():
                feat = layer.getFeature(fid)
                if not feat.isValid() or not feat.hasGeometry():
                    continue
                parts = self.clip(layer, fid, feat.geometry())
                if parts is None:
                    continue
                if not parts and not is_new:
                    self.warn("Geometry is fully covered by other features and was not clipped. "
                              "Press Ctrl+Z to undo the change.")
                    continue
                if not started:
                    layer.beginEditCommand("Avoid overlap")
                    started = True
                if not parts:
                    layer.deleteFeature(fid)
                    self.warn("The new feature was fully covered and has been removed (Ctrl+Z to restore).")
                    continue
                if QgsWkbTypes.isMultiType(layer.wkbType()):
                    geom = QgsGeometry.collectGeometry(parts)
                    geom.convertToMultiType()
                    layer.changeGeometry(fid, geom)
                else:
                    parts.sort(key=lambda p: p.area(), reverse=True)
                    layer.changeGeometry(fid, parts[0])
                    # single-part layer: extra parts become new features with copied attributes
                    pk = layer.primaryKeyAttributes()
                    attrs = {i: v for i, v in enumerate(feat.attributes()) if i not in pk}
                    for part in parts[1:]:
                        layer.addFeature(QgsVectorLayerUtils.createFeature(layer, part, attrs))
            if started:
                layer.endEditCommand()
                layer.triggerRepaint()
        except Exception as error:
            if started:
                layer.destroyEditCommand()
            self.warn(f"Failed: {error}")
        finally:
            self.busy = False

    def warn(self, text):
        self.iface.messageBar().pushMessage(TITLE, text, Qgis.MessageLevel.Warning, 8)
