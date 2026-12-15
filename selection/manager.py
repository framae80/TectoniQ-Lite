# -*- coding: utf-8 -*-
# TectoniQ-Lite: copy of TectoniQ-3D selection/manager.py (only the log tag differs).
"""One selection for every view (DB-06).

The section canvas, the QGIS map canvas, the 3D view and the Objects tab select
through this manager and never by calling each other.  The manager holds:

- the selected polylines, as ``(feature type, FeatureUID)`` pairs;
- or one other kind of selected thing (``"mesh"``, ``"point_layer"``, ``"dip"``,
  or a 3D-only kind) with its keys.

``selectionChanged(items, source)`` is emitted only when the selection really
changed.  ``source`` names the view that asked; :meth:`add_listener` registers a
view so that it does not receive its own change.  While the signal is being
delivered, a view that applies the change may fire its own selection signals
(``QgsVectorLayer.selectionChanged``, ``QTreeWidget.itemSelectionChanged``):
the manager ignores any request made during the delivery, so nothing echoes.

Only Qt is imported at module level; the QGIS message log is imported when a view fails.
"""

from qgis.PyQt.QtCore import QObject, pyqtSignal

# The views of the dock, and the dock method that applies a selection to each.
DOCK_LISTENERS = (
    ("section", "apply_selection_to_section"),
    ("objects", "apply_selection_to_objects_tab"),
    ("map", "apply_selection_to_map"),
    ("3d", "apply_selection_to_3d"),
)


def _clean(value):
    return str(value or "").strip()


class SelectionManager(QObject):
    """The current selection, shared by the views of the dock."""

    selectionChanged = pyqtSignal(object, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = ()
        self._other = None
        self._dispatching = False
        self._listeners = {}
        self.ignored_requests = 0

    # ---- normalisation ------------------------------------------------------------
    @staticmethod
    def normalize_items(items):
        """``((type, uid), ...)``: types upper case, empty uids dropped, each uid once, order kept."""
        result, seen = [], set()
        for item in items or ():
            if isinstance(item, str):
                feature_type, uid = "", item
            else:
                feature_type, uid = (tuple(item) + ("", ""))[:2]
            uid = _clean(uid)
            if not uid or uid in seen:
                continue
            seen.add(uid)
            result.append((_clean(feature_type).upper(), uid))
        return tuple(result)

    @staticmethod
    def normalize_other(other):
        """``(kind, (key, ...))`` or ``None``."""
        if not other:
            return None
        kind, keys = (tuple(other) + ((),))[:2]
        kind = _clean(kind)
        if isinstance(keys, str):
            keys = (keys,)
        keys = tuple(dict.fromkeys(_clean(key) for key in keys or () if _clean(key)))
        if not kind or not keys:
            return None
        return kind, keys

    @staticmethod
    def _identity(items, other):
        return frozenset(uid for _type, uid in items), other

    # ---- state ----------------------------------------------------------------------
    def selection(self):
        """The selected polylines, ``((type, uid), ...)``."""
        return self._items

    def selected_uids(self):
        return [uid for _type, uid in self._items]

    def other(self):
        """The other selected thing, ``(kind, keys)``, or ``None``."""
        return self._other

    def is_dispatching(self):
        return self._dispatching

    def set_selection(self, items, source, other=None):
        """Select ``items`` (polylines) or ``other``; return True if the selection changed.

        A request made while a change is being delivered is ignored: it is a view
        echoing the change it is applying.
        """
        if self._dispatching:
            self.ignored_requests += 1
            return False
        items = self.normalize_items(items)
        other = None if items else self.normalize_other(other)
        if self._identity(items, other) == self._identity(self._items, self._other):
            return False
        self._items, self._other = items, other
        self._dispatching = True
        try:
            self.selectionChanged.emit(items, str(source or ""))
        finally:
            self._dispatching = False
        return True

    def clear(self, source):
        return self.set_selection((), source)

    # ---- listeners ------------------------------------------------------------------
    def add_listener(self, name, callback):
        """Call ``callback(items, source)`` on every change that ``name`` did not make.

        A failing view is logged and does not stop the others.
        """
        name = str(name or "")

        def deliver(items, source, _name=name, _callback=callback):
            if source == _name:
                return
            try:
                _callback(items, source)
            except Exception as exc:  # one broken view must not break the others
                _log(f"[TectoniQ-Lite] selection: the {_name} view failed: {exc}")

        self.remove_listener(name)
        self._listeners[name] = deliver
        self.selectionChanged.connect(deliver)
        return deliver

    def remove_listener(self, name):
        deliver = self._listeners.pop(str(name or ""), None)
        if deliver is not None:
            try:
                self.selectionChanged.disconnect(deliver)
            except (TypeError, RuntimeError):
                pass

    def listener_names(self):
        return list(self._listeners)


def _log(message):
    try:
        from qgis.core import Qgis, QgsMessageLog

        QgsMessageLog.logMessage(message, "TectoniQ-Lite", level=Qgis.Warning)
    except Exception:
        pass


def manager_for(host, create=True):
    """The selection manager of ``host`` (the dock); created and wired on first use.

    The dock creates it in its constructor; a host built in a test without the dock
    constructor gets one here, wired to the ``apply_selection_to_*`` methods it has.
    """
    manager = getattr(host, "selection_manager", None)
    if manager is not None or not create:
        return manager
    parent = host if isinstance(host, QObject) else None
    manager = SelectionManager(parent)
    host.selection_manager = manager
    for name, method_name in DOCK_LISTENERS:
        callback = getattr(host, method_name, None)
        if callable(callback):
            manager.add_listener(name, callback)
    return manager


def publish(host, items, source, other=None):
    """``host``'s manager selects ``items`` (or ``other``) for ``source``; True if it changed."""
    manager = manager_for(host)
    if manager is None:
        return False
    return manager.set_selection(items, source, other=other)
