"""The geological database of a workspace: horizons, units, fault systems, faults and their relations (DB-01).

The ``gm_*`` tables of the workspace GeoPackage hold the definition; this module is the
only code that reads and writes them.  It has no QGIS import, in the style of
``geopackage_service.py``.  In memory the definition is a :class:`WorkspaceDatabase`:
the :class:`GeologicalModelSchema` of the structural scheme, the horizons list and the
units of the units table.

Rows of ``gm_structural_groups``, ``gm_elements`` and ``gm_units`` whose id starts with
``gocad_`` were written by the GOCAD import (``import_gocad_surfaces``), which predates
this module: they are not part of the definition, :func:`WorkspaceDatabaseStore.load`
skips them and :func:`WorkspaceDatabaseStore.save` never deletes or changes them.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

# TectoniQ-Lite: copy of TectoniQ-3D ``workspace/database.py``; only these imports differ
# (model_schema and the gm_* table definitions live in this package).
from .model_schema import (
    FaultRelation,
    GeologicalModelSchema,
    ModelElement,
    ModelGroup,
    ModelHorizon,
    ModelUnit,
    SemanticRelation,
    new_uid,
)
from .model_tables import MODEL_TABLES, ensure_model_table_columns


DATABASE_VERSION = 1
META_DATABASE_VERSION = "database_version"
META_PLUGIN_VERSION = "plugin_version"
META_MIGRATED_AT = "migrated_at"
META_SAVED_AT = "saved_at"
META_SCHEMA_EXTRA = "schema_extra_json"
# Rows written by the GOCAD import before DB-01 (see the module docstring).
FOREIGN_ID_PREFIX = "gocad_"
DEFAULT_HORIZON_COLOR = "#00ff00"
DEFAULT_UNIT_COLOR = "#cccccc"
# Names written by the digitizing defaults: placeholders, not object names.
GENERIC_LINE_NAMES = frozenset(("", "fault", "horizon"))
# Default kinematics of a fault (DB-02): the values of the Kinematics field of the fault lines.
KINEMATICS_OPTIONS = ("undefined", "normal", "reverse", "strike slip")
# Columns added by DB-02 (only added, never changed): table -> ((name, type), ...).
# gm_horizons.model_in_gempy (2026-11-15): the "GemPy" flag of a horizon; NULL (a row written before) = on.
# gm_elements.color (DB-02b, 2026-11-15): the display colour of a fault; NULL = not set.
# gm_elements.finite_fault (F-02, 2026-11-15): "Finite fault (experimental)"; NULL (a row written before) = off.
DB02_ADDED_COLUMNS = {"gm_elements": (("kinematics", "TEXT"), ("color", "TEXT"), ("finite_fault", "INTEGER")),
                      "gm_horizons": (("model_in_gempy", "INTEGER"),)}
# DB-02b: one-time step that gave every fault a colour (see database_migration.migrate_fault_colors).
META_FAULT_COLORS_MIGRATED = "fault_colors_migrated_at"
# Colour of a fault line that is not in the database (and of a fault with no colour).
FAULT_FALLBACK_COLOR = "#888888"
# Qualitative palette of new master faults (Tableau 10 without its grey, then three darker tones).
FAULT_PALETTE = ("#d62728", "#1f77b4", "#2ca02c", "#ff7f0e", "#9467bd", "#8c564b", "#e377c2", "#bcbd22",
                 "#17becf", "#393b79", "#637939", "#843c39")
# GemPy group of a fault: "<fault name>_series" (add_fault_to_schema, the migration), "_series_<n>" when taken.
FAULT_GROUP_SUFFIX = "_series"
_GENERATED_FAULT_GROUP = re.compile(r"^(?P<base>.*)_series(?:_(?P<n>\d+))?$", re.IGNORECASE)


class DatabaseError(RuntimeError):
    """The database could not be read or written; nothing was changed."""


class DatabaseLockedError(DatabaseError):
    """The GeoPackage is locked by another program (or read-only)."""


def normalize_name(value) -> str:
    """Spaces collapsed, as ``_normalize_workspace_name`` of the dock."""
    return " ".join(str(value or "").strip().split())


def name_key(value) -> str:
    """Key used to compare names: spaces collapsed and case ignored."""
    return normalize_name(value).casefold()


def fault_group_name(fault_name, taken=()) -> str:
    """``"<fault name>_series"``, or ``"<fault name>_series_<n>"`` when another group already has that name."""
    base = f"{normalize_name(fault_name)}{FAULT_GROUP_SUFFIX}"
    keys = {name_key(value) for value in taken}
    name, suffix = base, 2
    while name_key(name) in keys:
        name, suffix = f"{base}_{suffix}", suffix + 1
    return name


def sync_fault_group_names(schema) -> list[tuple[str, str]]:
    """Name the GemPy group of every fault after the fault (in place); ``[(old, new), ...]`` changed.

    Every fault is its own GemPy group, named ``"<fault>_series"`` when the fault is created.
    Renaming the fault used to leave the group with the old name, so GemPy, the run files and
    the result showed a group (series) named after a fault that no longer exists.  Only groups
    that hold exactly one fault and have such a generated name (``..._series`` or
    ``..._series_<n>``) are renamed; a group with any other name (kept by the migration from an
    older workspace) or holding several faults keeps it.
    """
    members: dict[str, list] = {}
    for element in schema.elements:
        members.setdefault(element.group_uid, []).append(element)
    stale = []
    for group in schema.groups:
        faults = members.get(group.uid) or []
        if not group.is_fault or len(faults) != 1 or not normalize_name(faults[0].name):
            continue
        current = normalize_name(group.name)
        match = _GENERATED_FAULT_GROUP.match(current) if current else None
        if current and match is None:
            continue  # a name of its own
        if match is not None and name_key(match.group("base")) == name_key(faults[0].name):
            continue  # already named after its fault
        stale.append((group, faults[0]))
    stale_uids = {group.uid for group, _fault in stale}
    taken = [group.name for group in schema.groups if group.uid not in stale_uids]
    changes = []
    for group, fault in stale:
        new = fault_group_name(fault.name, taken)
        taken.append(new)
        if new != group.name:
            changes.append((group.name, new))
            group.name = new
    return changes


def next_fault_color(used=()) -> str:
    """The first colour of :data:`FAULT_PALETTE` not in ``used``; past the end, the palette again in turn."""
    used = [str(value or "").casefold() for value in used if value]
    for color in FAULT_PALETTE:
        if color.casefold() not in used:
            return color
    return FAULT_PALETTE[len(used) % len(FAULT_PALETTE)]


def plugin_version(plugin_dir: str | Path | None = None) -> str:
    """``version=`` of the plugin's ``metadata.txt``; empty when unknown."""
    base = Path(plugin_dir) if plugin_dir else Path(__file__).resolve().parent.parent
    try:
        for line in (base / "metadata.txt").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip().lower().startswith("version="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def _float_or_none(value):
    if value is None:
        return None
    text = str(value).strip().replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _encode(value):
    """Free-typed fields (``confidence``) keep their type through a TEXT column."""
    return None if value is None else json.dumps(value)


def _decode(value):
    if value is None:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value  # written by something else: keep the text


def _bool(value, default=False) -> bool:
    return default if value is None else bool(value)


@dataclass
class WorkspaceDatabase:
    """One loaded copy of the definition.

    ``units`` are the rows of the units table, in their order; a unit that is also part
    of the structural scheme is the same object in ``schema.units``.
    """

    schema: GeologicalModelSchema = field(default_factory=GeologicalModelSchema)
    horizons: list[ModelHorizon] = field(default_factory=list)
    units: list[ModelUnit] = field(default_factory=list)
    # DB-02: default kinematics of each fault, by element UID (column ``gm_elements.kinematics``).
    element_kinematics: dict[str, str] = field(default_factory=dict)
    # DB-02b: display colour of each fault, by element UID (column ``gm_elements.color``).
    element_colors: dict[str, str] = field(default_factory=dict)

    # ---- rows in the shape of the Workspace tab tables --------------------------------
    # Built once per object: a definition is replaced, not edited, after it is loaded
    # or composed (the dock asks for these rows once per digitized line in a refresh).
    def horizon_rows(self) -> list[dict]:
        rows = self.__dict__.get("_horizon_rows")
        if rows is None:
            rows = [{"name": item.name, "color": item.color, "width": float(item.width)} for item in self.horizons]
            for row, item in zip(rows, self.horizons):
                if not getattr(item, "model_in_gempy", True):
                    row["model_in_gempy"] = False  # only when off: the rows keep their shape otherwise
            self.__dict__["_horizon_rows"] = rows
        return list(rows)

    def unit_rows(self) -> list[dict]:
        rows = self.__dict__.get("_unit_rows")
        if rows is None:
            rows = self._build_unit_rows()
            self.__dict__["_unit_rows"] = rows
        return list(rows)

    def _build_unit_rows(self) -> list[dict]:
        return [
            {
                "name": unit.name,
                "bottom_horizon": unit.bottom_horizon,
                "color": unit.color or DEFAULT_UNIT_COLOR,
                "age_notes": unit.age_notes,
                "average_thickness": unit.average_thickness,
                "velocity_v0": unit.velocity_v0,
                "velocity_k": unit.velocity_k,
                # legacy fields, as the units table writes them
                "gempy_group": unit.name,
                "gempy_relation": "ERODE",
            }
            for unit in self.units
        ]

    # ---- read helpers ---------------------------------------------------------------
    def horizon_names(self) -> list[str]:
        return [normalize_name(item.name) for item in self.horizons if normalize_name(item.name)]

    def unit_names(self) -> list[str]:
        return [normalize_name(unit.name) for unit in self.units if normalize_name(unit.name)]

    def horizon_style(self, name) -> dict | None:
        target = normalize_name(name)
        for row in self.horizon_rows():
            if normalize_name(row.get("name")) == target:
                return row
        return None

    def unit_style(self, name) -> dict | None:
        target = normalize_name(name)
        for row in self.unit_rows():
            if normalize_name(row.get("name")) == target:
                return row
        return None

    def fault_group_uids(self) -> set[str]:
        return {group.uid for group in self.schema.groups if group.is_fault}

    def faults(self) -> list[ModelElement]:
        """Every fault element (one per fault), in the order of the scheme."""
        fault_groups = self.fault_group_uids()
        return [element for element in self.schema.elements if element.group_uid in fault_groups]

    def fault_color(self, uid_or_name) -> str:
        """Colour of a fault, by element UID, else by fault name (spaces collapsed, case ignored); "" when none."""
        lookup = self.__dict__.get("_fault_colors")
        if lookup is None:
            by_uid, by_name = {}, {}
            for element in self.faults():
                color = str(self.element_colors.get(element.uid) or "")
                if color:
                    by_uid[element.uid] = color
                    by_name.setdefault(name_key(element.name), color)
            lookup = self.__dict__["_fault_colors"] = (by_uid, by_name)
        value = str(uid_or_name or "")
        if not value:
            return ""
        return lookup[0].get(value) or lookup[1].get(name_key(value), "")

    def master_faults(self) -> list[ModelElement]:
        return [element for element in self.faults() if element.is_main and not element.parent_element_uid]

    def secondary_faults(self, master_uid: str | None = None) -> list[ModelElement]:
        return [
            element for element in self.faults()
            if element.parent_element_uid and (master_uid is None or element.parent_element_uid == master_uid)
        ]

    def object_by_uid(self, uid) -> tuple[str, Any] | None:
        """``(kind, object)`` for a horizon, unit, element (fault or surface) or group UID."""
        uid = str(uid or "")
        if not uid:
            return None
        for kind, items in (
            ("horizon", self.horizons),
            ("unit", self.all_units()),
            ("element", self.schema.elements),
            ("group", self.schema.groups),
        ):
            for item in items:
                if item.uid == uid:
                    return kind, item
        return None

    def all_units(self) -> list[ModelUnit]:
        """Units of the scheme, then the units listed only in the units table."""
        seen = {unit.uid for unit in self.schema.units}
        return list(self.schema.units) + [unit for unit in self.units if unit.uid not in seen]

    # ---- comparison -----------------------------------------------------------------
    def to_dict(self) -> dict:
        schema_uids = {unit.uid for unit in self.schema.units}
        return {
            "schema": self.schema.to_dict(),
            "horizons": [vars(item).copy() for item in self.horizons],
            "units": [vars(unit).copy() for unit in self.units],
            "table_units_in_schema": [unit.uid in schema_uids for unit in self.units],
            "element_kinematics": dict(sorted((str(key), str(value)) for key, value in self.element_kinematics.items())),
            "element_colors": dict(sorted((str(key), str(value)) for key, value in self.element_colors.items())),
        }

    def signature(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, default=str)


def compose_database(schema_payload, horizon_rows, unit_rows, horizon_uids=None, unit_uids=None,
                     previous: WorkspaceDatabase | None = None):
    """Build a definition from the structural scheme and the rows of the two Workspace tables.

    ``horizon_uids``/``unit_uids`` run parallel to the rows (None or "" = no UID yet).  A
    row with an empty name is left out.  A unit row is the scheme unit with its UID; a row
    without a valid UID takes the scheme unit of the same name (spaces collapsed) that no
    other row has taken; otherwise it is a unit listed only in the units table.  A horizon
    row without a UID takes the UID of the horizon of the same name in ``previous``.

    Returns ``(definition, horizon_row_uids, unit_row_uids)``: the UID of every row (None
    for a row left out), so the caller can keep it with the row.
    """
    if isinstance(schema_payload, GeologicalModelSchema):
        schema = GeologicalModelSchema.from_dict(schema_payload.to_dict())
    else:
        schema = GeologicalModelSchema.from_dict(schema_payload or {})
    previous_horizons = {}
    previous_flags = {}
    for item in (previous.horizons if previous else []):
        previous_horizons.setdefault(normalize_name(item.name), item.uid)
        previous_flags[item.uid] = bool(getattr(item, "model_in_gempy", True))
    horizon_rows = list(horizon_rows or [])
    horizon_uids = list(horizon_uids or [])
    horizons, horizon_row_uids, used = [], [], set()
    for index, row in enumerate(horizon_rows):
        name = normalize_name(row.get("name"))
        if not name:
            horizon_row_uids.append(None)
            continue
        uid = horizon_uids[index] if index < len(horizon_uids) else None
        if not uid or uid in used:
            candidate = previous_horizons.get(name)
            uid = candidate if candidate and candidate not in used else None
        uid = uid or new_uid()
        used.add(uid)
        try:
            width = float(row.get("width", 2.0))
        except (TypeError, ValueError):
            width = 2.0
        gempy_flag = row.get("model_in_gempy")
        if gempy_flag is None:  # a row without the flag keeps the one of the horizon it was built from
            gempy_flag = previous_flags.get(uid, True)
        horizons.append(ModelHorizon(uid=uid, name=name, color=str(row.get("color") or DEFAULT_HORIZON_COLOR),
                                     width=width, order=len(horizons), model_in_gempy=bool(gempy_flag)))
        horizon_row_uids.append(uid)

    schema_units = {unit.uid: unit for unit in schema.units}
    previous_units = {unit.uid: unit for unit in (previous.units if previous else [])}
    unit_rows = list(unit_rows or [])
    unit_uids = list(unit_uids or [])
    wanted = [unit_uids[index] if index < len(unit_uids) else None for index in range(len(unit_rows))]
    claimed: set[str] = set()
    for index, row in enumerate(unit_rows):
        uid = wanted[index]
        if normalize_name(row.get("name")) and uid in schema_units and uid not in claimed:
            claimed.add(uid)
        elif uid in claimed:
            wanted[index] = None  # a second row with the same UID gets its own
    table_units: list[ModelUnit] = []
    unit_row_uids: list[str | None] = []
    taken: set[str] = set()
    for index, row in enumerate(unit_rows):
        name = normalize_name(row.get("name"))
        if not name:
            unit_row_uids.append(None)
            continue
        uid = wanted[index]
        unit = schema_units.get(uid) if uid and uid not in taken else None
        if unit is None:
            # same name, spaces collapsed (a case variant is another unit: one row keeps one spelling)
            unit = next((item for item in schema.units if item.uid not in claimed and normalize_name(item.name) == name),
                        None)
            if unit is not None:
                claimed.add(unit.uid)
            else:
                if not uid or uid in taken or uid in schema_units:
                    uid = new_uid()
                base = previous_units.get(uid)
                unit = ModelUnit(uid=uid, name=name, group_uid="", element_uid=None,
                                 relative_age=base.relative_age if base else None,
                                 lithology=base.lithology if base else None,
                                 source=base.source if base else None,
                                 confidence=base.confidence if base else None)
        taken.add(unit.uid)
        unit.name = name
        unit.unit_order = len(table_units)
        unit.bottom_horizon = normalize_name(row.get("bottom_horizon"))
        unit.color = str(row.get("color") or DEFAULT_UNIT_COLOR)
        unit.age_notes = str(row.get("age_notes") or "").strip()
        unit.average_thickness = str(row.get("average_thickness") or "").strip()
        unit.velocity_v0 = _float_or_none(row.get("velocity_v0"))
        unit.velocity_k = _float_or_none(row.get("velocity_k"))
        table_units.append(unit)
        unit_row_uids.append(unit.uid)
    for unit in schema.units:
        if unit.uid not in taken:
            unit.unit_order = None
    element_uids = {element.uid for element in schema.elements}
    kinematics = {uid: value for uid, value in (previous.element_kinematics if previous else {}).items()
                  if uid in element_uids and value}
    colors = {uid: value for uid, value in (getattr(previous, "element_colors", None) or {}).items()
              if uid in element_uids and value}
    return (WorkspaceDatabase(schema=schema, horizons=horizons, units=table_units, element_kinematics=kinematics,
                              element_colors=colors),
            horizon_row_uids, unit_row_uids)


class WorkspaceDatabaseStore:
    """Load and save the definition in the ``gm_*`` tables of one GeoPackage."""

    def __init__(self, gpkg_path: str | Path, *, timeout: float = 2.0):
        self.path = Path(gpkg_path)
        self.timeout = float(timeout)

    # ---- connections ----------------------------------------------------------------
    def _read_connection(self) -> sqlite3.Connection:
        uri = self.path.resolve().as_uri() + "?mode=ro"
        return sqlite3.connect(uri, uri=True, timeout=self.timeout)

    def connect_for_write(self) -> sqlite3.Connection:
        """Open the file and take the write lock (``BEGIN IMMEDIATE``).

        Raises :class:`DatabaseLockedError` when another program holds the file.  The
        caller commits or rolls back.  The GeoPackage triggers name spatial functions
        that plain SQLite lacks; stand-ins are registered so an UPDATE of attributes
        compiles (their bodies run only when a feature id changes, which never happens
        here).
        """
        if not self.path.exists():
            raise DatabaseError(f"The GeoPackage does not exist: {self.path}")
        try:
            connection = sqlite3.connect(str(self.path), timeout=self.timeout, isolation_level=None)
        except sqlite3.Error as exc:
            raise DatabaseLockedError(str(exc)) from exc
        _register_gpkg_stand_ins(connection)
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            connection.close()
            raise DatabaseLockedError(str(exc)) from exc
        return connection

    # ---- meta -----------------------------------------------------------------------
    def meta(self) -> dict[str, str]:
        """The ``gm_meta`` table as a dict; empty when it is missing or unreadable."""
        if not self.path.exists():
            return {}
        try:
            connection = self._read_connection()
        except sqlite3.Error:
            return {}
        try:
            return _read_meta(connection)
        except sqlite3.Error:
            return {}
        finally:
            connection.close()

    def database_version(self) -> int | None:
        value = self.meta().get(META_DATABASE_VERSION)
        try:
            return int(value) if value not in (None, "") else None
        except ValueError:
            return None

    def is_migrated(self) -> bool:
        return self.database_version() is not None

    # ---- load / save ----------------------------------------------------------------
    def load(self, connection: sqlite3.Connection | None = None) -> WorkspaceDatabase:
        """The definition stored in the tables. Raises :class:`DatabaseError` if unreadable."""
        own = connection is None
        try:
            if own:
                connection = self._read_connection()
            return _load(connection)
        except sqlite3.Error as exc:
            raise DatabaseError(f"The database tables could not be read: {exc}") from exc
        finally:
            if own and connection is not None:
                connection.close()

    def save(self, database: WorkspaceDatabase, *, meta: dict[str, str] | None = None,
             connection: sqlite3.Connection | None = None) -> WorkspaceDatabase:
        """Write every ``gm_*`` table of the definition in one SQLite transaction.

        The rows are read back inside the transaction and compared with ``database``: if
        anything would be lost, the transaction is rolled back and :class:`DatabaseError`
        raised, so a failed save leaves the tables as they were.  With ``connection`` (from
        :meth:`connect_for_write`) the caller owns the transaction and nothing is committed
        here.  Returns the definition as read back.
        """
        own = connection is None
        database = canonical_database(database)
        if own:
            connection = self.connect_for_write()
        try:
            _ensure_tables(connection)
            _write(connection, database)
            values = {META_PLUGIN_VERSION: plugin_version(), META_SAVED_AT: datetime.now().isoformat(timespec="seconds")}
            values.update(meta or {})
            _write_meta(connection, values)
            stored = _load(connection)
            if stored.signature() != database.signature():
                raise DatabaseError("The database tables would not hold the definition as given; nothing was saved.")
            if own:
                connection.execute("COMMIT")
            return stored
        except BaseException as exc:
            if own:
                try:
                    connection.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            if isinstance(exc, sqlite3.Error):
                raise DatabaseError(f"The database could not be saved: {exc}") from exc
            raise
        finally:
            if own:
                connection.close()


def _text(value):
    return None if value is None else str(value)


def _real(value):
    return None if value is None else float(value)


def _integer(value):
    if value is None:
        return None
    number = float(value)
    return int(number) if number.is_integer() else number


def canonical_database(database: WorkspaceDatabase) -> WorkspaceDatabase:
    """A copy with the types the tables store (flags as bool, REAL columns as float, ...).

    Relations repeated with the same key of their table are kept once (the first);
    horizons get their list position as order; the GemPy group of a renamed fault takes the
    name of the fault (:func:`sync_fault_group_names`).
    """
    schema = GeologicalModelSchema.from_dict(database.schema.to_dict())
    for group in schema.groups:
        group.uid, group.name = str(group.uid), str(group.name or "")
        group.geological_type, group.gempy_relation = _text(group.geological_type), _text(group.gempy_relation)
        group.parent_event_id = _text(group.parent_event_id)
        group.stack_order = _integer(group.stack_order)
        group.is_fault, group.is_active = bool(group.is_fault), bool(group.is_active)
        group.fault_passive, group.fault_cut_at_tips = bool(group.fault_passive), bool(group.fault_cut_at_tips)
        group.kernel_range_m, group.fault_tip_extension_m = _real(group.kernel_range_m), _real(group.fault_tip_extension_m)
        group.fault_corridor_m = _real(group.fault_corridor_m)
    for element in schema.elements:
        element.uid, element.name, element.group_uid = str(element.uid), str(element.name or ""), str(element.group_uid or "")
        element.role, element.parent_element_uid = _text(element.role), _text(element.parent_element_uid) or None
        element.order_in_group, element.polarity = _integer(element.order_in_group), _integer(element.polarity)
        element.surface_points_nugget = _real(element.surface_points_nugget)
        element.orientations_nugget = _real(element.orientations_nugget)
        element.is_active, element.is_main = bool(element.is_active), bool(element.is_main)
        element.finite_fault = bool(getattr(element, "finite_fault", False))

    def canonical_unit(unit):
        unit.uid, unit.name, unit.group_uid = str(unit.uid), str(unit.name or ""), str(unit.group_uid or "")
        unit.element_uid = _text(unit.element_uid)
        unit.relative_age, unit.lithology = _text(unit.relative_age), _text(unit.lithology)
        unit.color, unit.source = _text(unit.color), _text(unit.source)
        unit.is_active = bool(unit.is_active)
        unit.unit_order = None if unit.unit_order is None else int(unit.unit_order)
        unit.bottom_horizon, unit.average_thickness = str(unit.bottom_horizon or ""), str(unit.average_thickness or "")
        unit.age_notes = str(unit.age_notes or "")
        unit.velocity_v0, unit.velocity_k = _real(unit.velocity_v0), _real(unit.velocity_k)
        return unit

    by_uid = {}
    for unit in schema.units:
        by_uid[str(unit.uid)] = canonical_unit(unit)
    units = []
    for order, unit in enumerate(database.units):
        target = by_uid.get(str(unit.uid))
        if target is not None:
            for name in ("bottom_horizon", "average_thickness", "age_notes", "velocity_v0",
                         "velocity_k", "color", "name"):
                setattr(target, name, getattr(unit, name))
        else:
            target = canonical_unit(ModelUnit(**vars(unit)))
        target.unit_order = order
        units.append(target)
    listed = {unit.uid for unit in units}
    for unit in schema.units:
        if unit.uid not in listed:
            unit.unit_order = None
    seen = set()
    relations = []
    for relation in schema.fault_relations:
        key = (relation.fault_group_uid, relation.target_group_uid)
        if key in seen:
            continue
        seen.add(key)
        relation.relation_type, relation.source = str(relation.relation_type), _text(relation.source)
        relation.enabled, relation.notes = bool(relation.enabled), str(relation.notes or "")
        relations.append(relation)
    schema.fault_relations = relations
    seen = set()
    chronology = []
    for relation in schema.chronology:
        if relation.relation_type == "younger_than":
            key = (relation.target_uid, relation.source_uid, relation.relation_type)
        else:
            key = (relation.source_uid, relation.target_uid, relation.relation_type)
        if key in seen:
            continue
        seen.add(key)
        relation.source = _text(relation.source)
        chronology.append(relation)
    schema.chronology = chronology
    horizons = [ModelHorizon(uid=str(item.uid), name=str(item.name or ""), color=str(item.color or DEFAULT_HORIZON_COLOR),
                             width=float(item.width), order=index,
                             model_in_gempy=bool(getattr(item, "model_in_gempy", True)))
                for index, item in enumerate(database.horizons)]
    sync_fault_group_names(schema)
    element_uids = {element.uid for element in schema.elements}
    kinematics = {str(uid): str(value) for uid, value in (getattr(database, "element_kinematics", None) or {}).items()
                  if str(uid) in element_uids and value not in (None, "")}
    colors = {str(uid): str(value) for uid, value in (getattr(database, "element_colors", None) or {}).items()
              if str(uid) in element_uids and value not in (None, "")}
    return WorkspaceDatabase(schema=schema, horizons=horizons, units=units, element_kinematics=kinematics,
                             element_colors=colors)


def _register_gpkg_stand_ins(connection: sqlite3.Connection) -> None:
    def _never(*_args):
        raise sqlite3.OperationalError("geometry change is not allowed on this connection")

    connection.create_function("ST_IsEmpty", 1, lambda _geom: 0)
    for name in ("ST_MinX", "ST_MaxX", "ST_MinY", "ST_MaxY"):
        connection.create_function(name, 1, _never)


def _ensure_tables(connection: sqlite3.Connection) -> None:
    for table in ("gm_structural_groups", "gm_elements", "gm_units", "gm_fault_relations",
                  "gm_chronology", "gm_horizons", "gm_meta"):
        connection.execute(f"CREATE TABLE IF NOT EXISTS {table} ({MODEL_TABLES[table]})")
    ensure_model_table_columns(connection)
    _ensure_db02_columns(connection)


def _ensure_db02_columns(connection: sqlite3.Connection) -> None:
    """Add the columns of :data:`DB02_ADDED_COLUMNS` that are missing (inside the caller's transaction)."""
    for table, columns in DB02_ADDED_COLUMNS.items():
        existing = {name.casefold() for name in _columns(connection, table)}
        if not existing:
            continue
        for name, kind in columns:
            if name.casefold() not in existing:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


def _table_exists(connection, table) -> bool:
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone() is not None


def _columns(connection, table) -> set[str]:
    return {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")}


def _read_meta(connection) -> dict[str, str]:
    if not _table_exists(connection, "gm_meta"):
        return {}
    return {str(key): "" if value is None else str(value) for key, value in connection.execute("SELECT key, value FROM gm_meta")}


def _write_meta(connection, values: dict[str, Any]) -> None:
    for key, value in values.items():
        connection.execute("INSERT OR REPLACE INTO gm_meta(key, value) VALUES (?, ?)", (str(key), None if value is None else str(value)))


def _own(column: str) -> str:
    return f"substr(coalesce({column}, ''), 1, {len(FOREIGN_ID_PREFIX)}) != '{FOREIGN_ID_PREFIX}'"


def _select(connection, table, columns, where="", order="rowid"):
    present = _columns(connection, table)
    selected = ", ".join(column if column in present else "NULL" for column in columns)
    sql = f"SELECT {selected} FROM {table}"
    if where:
        sql += f" WHERE {where}"
    return connection.execute(sql + f" ORDER BY {order}").fetchall()


def _load(connection) -> WorkspaceDatabase:
    for table in ("gm_structural_groups", "gm_elements", "gm_units"):
        if not _table_exists(connection, table):
            return WorkspaceDatabase()
    meta = _read_meta(connection)
    extra = {}
    try:
        extra = json.loads(meta.get(META_SCHEMA_EXTRA) or "{}") or {}
    except ValueError:
        extra = {}
    schema = GeologicalModelSchema(
        schema_version=int(extra.get("schema_version", 2) or 2),
        semantic_relations=[SemanticRelation(**row) for row in extra.get("semantic_relations", []) or []],
        propagation_rules=list(extra.get("propagation_rules", []) or []),
        data_mappings=list(extra.get("data_mappings", []) or []),
        legacy_migration=dict(extra.get("legacy_migration", {}) or {}),
    )
    for row in _select(connection, "gm_structural_groups", (
            "group_id", "group_name", "geological_type", "stack_order", "gempy_relation", "is_fault", "is_active",
            "parent_event_id", "kernel_range_m", "fault_passive", "fault_cut_at_tips", "fault_tip_extension_m",
            "fault_corridor_m"), _own("group_id")):
        schema.groups.append(ModelGroup(
            uid=row[0], name=row[1] or "", geological_type=row[2], stack_order=_integer(row[3]), gempy_relation=row[4],
            is_fault=_bool(row[5]), is_active=_bool(row[6], True), parent_event_id=row[7], kernel_range_m=_real(row[8]),
            fault_passive=_bool(row[9]), fault_cut_at_tips=_bool(row[10]), fault_tip_extension_m=_real(row[11]),
            fault_corridor_m=_real(row[12]),
        ))
    for row in _select(connection, "gm_elements", (
            "element_id", "element_name", "group_id", "element_role", "order_in_group", "polarity",
            "surface_points_nugget", "orientations_nugget", "is_active", "parent_element_id", "is_main"),
            _own("element_id")):
        schema.elements.append(ModelElement(
            uid=row[0], name=row[1] or "", group_uid=row[2] or "", role=row[3], order_in_group=_integer(row[4]),
            polarity=_integer(row[5]), surface_points_nugget=_real(row[6]), orientations_nugget=_real(row[7]),
            is_active=_bool(row[8], True), parent_element_uid=row[9] or None, is_main=_bool(row[10]),
        ))
    element_kinematics = {}
    if "kinematics" in _columns(connection, "gm_elements"):
        for uid, value in _select(connection, "gm_elements", ("element_id", "kinematics"), _own("element_id")):
            if value not in (None, ""):
                element_kinematics[str(uid)] = str(value)
    if "finite_fault" in _columns(connection, "gm_elements"):  # F-02: a workspace saved before has no column (off)
        finite = {str(uid) for uid, value in _select(connection, "gm_elements", ("element_id", "finite_fault"),
                                                     _own("element_id")) if _bool(value)}
        for element in schema.elements:
            element.finite_fault = element.uid in finite
    element_colors = {}
    if "color" in _columns(connection, "gm_elements"):
        for uid, value in _select(connection, "gm_elements", ("element_id", "color"), _own("element_id")):
            if value not in (None, ""):
                element_colors[str(uid)] = str(value)
    table_units = []
    for row in _select(connection, "gm_units", (
            "unit_id", "unit_name", "group_id", "element_id", "relative_age", "lithology", "color", "source",
            "confidence", "is_active", "unit_order", "bottom_horizon", "average_thickness", "age_notes",
            "velocity_v0", "velocity_k", "in_model_schema"), _own("unit_id")):
        unit = ModelUnit(
            uid=row[0], name=row[1] or "", group_uid=row[2] or "", element_uid=row[3], relative_age=row[4],
            lithology=row[5], color=row[6], source=row[7], confidence=_decode(row[8]), is_active=_bool(row[9], True),
            unit_order=None if row[10] is None else int(row[10]), bottom_horizon=row[11] or "",
            average_thickness=row[12] or "", age_notes=row[13] or "", velocity_v0=_real(row[14]),
            velocity_k=_real(row[15]),
        )
        if _bool(row[16], True):
            schema.units.append(unit)
        if unit.unit_order is not None:
            table_units.append(unit)
    table_units.sort(key=lambda unit: unit.unit_order)
    if _table_exists(connection, "gm_fault_relations"):
        for row in _select(connection, "gm_fault_relations", (
                "fault_group_id", "target_group_id", "relation_type", "enabled", "source", "confidence", "notes")):
            schema.fault_relations.append(FaultRelation(
                fault_group_uid=row[0], target_group_uid=row[1], relation_type=row[2], enabled=_bool(row[3], True),
                source=row[4], confidence=_decode(row[5]), notes=row[6] or "",
            ))
    if _table_exists(connection, "gm_chronology"):
        for row in _select(connection, "gm_chronology", (
                "older_group_id", "younger_group_id", "relation", "source", "confidence")):
            older, younger, relation = row[0], row[1], row[2]
            source_uid, target_uid = (younger, older) if relation == "younger_than" else (older, younger)
            schema.chronology.append(SemanticRelation(
                source_uid=source_uid, target_uid=target_uid, relation_type=relation,
                source=row[3], confidence=_decode(row[4]),
            ))
    horizons = []
    if _table_exists(connection, "gm_horizons"):
        for row in _select(connection, "gm_horizons", ("horizon_id", "horizon_name", "color", "line_width", "horizon_order",
                                                       "model_in_gempy"), order="horizon_order, rowid"):
            horizons.append(ModelHorizon(uid=row[0], name=row[1] or "", color=row[2] or DEFAULT_HORIZON_COLOR,
                                         width=2.0 if row[3] is None else float(row[3]), order=len(horizons),
                                         model_in_gempy=_bool(row[5], True)))
    # a fault renamed before 2026-11-15 left its GemPy group with the old name: read it under the new one
    sync_fault_group_names(schema)
    return WorkspaceDatabase(schema=schema, horizons=horizons, units=table_units, element_kinematics=element_kinematics,
                             element_colors=element_colors)


def _write(connection, database: WorkspaceDatabase) -> None:
    schema = database.schema
    for table, key in (("gm_structural_groups", "group_id"), ("gm_elements", "element_id"), ("gm_units", "unit_id")):
        connection.execute(f"DELETE FROM {table} WHERE {_own(key)}")
    for table in ("gm_fault_relations", "gm_chronology", "gm_horizons"):
        connection.execute(f"DELETE FROM {table}")
    connection.executemany(
        "INSERT INTO gm_structural_groups(group_id, group_name, geological_type, stack_order, gempy_relation, is_fault, "
        "is_active, parent_event_id, kernel_range_m, fault_passive, fault_cut_at_tips, fault_tip_extension_m, "
        "fault_corridor_m) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(group.uid, group.name, group.geological_type, group.stack_order, group.gempy_relation, int(bool(group.is_fault)),
          int(bool(group.is_active)), group.parent_event_id, group.kernel_range_m, int(bool(group.fault_passive)),
          int(bool(group.fault_cut_at_tips)), group.fault_tip_extension_m, group.fault_corridor_m)
         for group in schema.groups],
    )
    connection.executemany(
        "INSERT INTO gm_elements(element_id, element_name, group_id, element_role, order_in_group, polarity, "
        "surface_points_nugget, orientations_nugget, is_active, parent_element_id, is_main) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(element.uid, element.name, element.group_uid, element.role, element.order_in_group, element.polarity,
          element.surface_points_nugget, element.orientations_nugget, int(bool(element.is_active)),
          element.parent_element_uid, int(bool(element.is_main)))
         for element in schema.elements],
    )
    kinematics = getattr(database, "element_kinematics", None) or {}
    if kinematics:
        connection.executemany("UPDATE gm_elements SET kinematics = ? WHERE element_id = ?",
                               [(str(value), str(uid)) for uid, value in kinematics.items() if value])
    colors = getattr(database, "element_colors", None) or {}
    if colors:
        connection.executemany("UPDATE gm_elements SET color = ? WHERE element_id = ?",
                               [(str(value), str(uid)) for uid, value in colors.items() if value])
    finite = [element.uid for element in schema.elements if getattr(element, "finite_fault", False)]
    if finite:  # F-02; a row left NULL is off
        connection.executemany("UPDATE gm_elements SET finite_fault = 1 WHERE element_id = ?",
                               [(str(uid),) for uid in finite])
    schema_uids = {unit.uid for unit in schema.units}
    unit_rows = []
    for unit in database.all_units():
        unit_rows.append((
            unit.uid, unit.name, unit.group_uid, unit.element_uid, unit.relative_age, unit.lithology, unit.color,
            unit.source, _encode(unit.confidence), int(bool(unit.is_active)), unit.unit_order, unit.bottom_horizon,
            unit.average_thickness, unit.age_notes, unit.velocity_v0, unit.velocity_k, int(unit.uid in schema_uids),
        ))
    connection.executemany(
        "INSERT INTO gm_units(unit_id, unit_name, group_id, element_id, relative_age, lithology, color, source, "
        "confidence, is_active, unit_order, bottom_horizon, average_thickness, age_notes, velocity_v0, velocity_k, "
        "in_model_schema) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        unit_rows,
    )
    connection.executemany(
        "INSERT INTO gm_fault_relations(fault_group_id, target_group_id, relation_type, enabled, source, confidence, notes) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(relation.fault_group_uid, relation.target_group_uid, relation.relation_type, int(bool(relation.enabled)),
          relation.source, _encode(relation.confidence), relation.notes) for relation in schema.fault_relations],
    )
    chronology = []
    for relation in schema.chronology:
        if relation.relation_type == "younger_than":
            older, younger = relation.target_uid, relation.source_uid
        else:
            older, younger = relation.source_uid, relation.target_uid
        chronology.append((older, younger, relation.relation_type, relation.source, _encode(relation.confidence)))
    connection.executemany(
        "INSERT INTO gm_chronology(older_group_id, younger_group_id, relation, source, confidence) VALUES (?, ?, ?, ?, ?)",
        chronology,
    )
    connection.executemany(
        "INSERT INTO gm_horizons(horizon_id, horizon_name, color, line_width, horizon_order, model_in_gempy) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [(item.uid, item.name, item.color, item.width, index, int(bool(getattr(item, "model_in_gempy", True))))
         for index, item in enumerate(database.horizons)],
    )
    extra = {
        "schema_version": schema.schema_version,
        "semantic_relations": [asdict(row) for row in schema.semantic_relations],
        "propagation_rules": schema.propagation_rules,
        "data_mappings": schema.data_mappings,
        "legacy_migration": schema.legacy_migration,
    }
    _write_meta(connection, {META_SCHEMA_EXTRA: json.dumps(extra, default=str)})


def gpkg_path_for_workspace(workspace_path: str) -> str:
    return os.path.join(workspace_path, "geosection_data.gpkg") if workspace_path else ""
