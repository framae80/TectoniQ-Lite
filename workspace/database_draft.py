# -*- coding: utf-8 -*-
"""Editing logic of the Define Database window, without Qt.

TectoniQ-Lite: :class:`DatabaseDraft` is copied verbatim from TectoniQ-3D
``ui/database_dialog.py`` (DB-02), so that a horizon, unit or fault created, renamed,
moved or removed in TectoniQ-Lite gets exactly the structure TectoniQ-3D gives it
(one GemPy fault group per fault, master before its secondary faults, the master
offsets its secondary faults, palette colours, ...).  Keep in step with TectoniQ-3D.
"""
from __future__ import annotations

import copy

from . import database as db
from .basement import BASEMENT_BOTTOM_LABEL, basement_unit_name, normalize_bottom_horizon
from .geology import add_fault_to_schema, parse_velocity, velocity_text


def _tr(text):
    return text


NEW_ORDER = 1_000_000  # stack order of a group created in the draft, until Apply places it
STACK_RELATIONS = (("ERODE", "Erode"), ("ONLAP", "Onlap"), ("BASEMENT", "Basement"))
SECONDARY_NOTE = ("A secondary fault is displaced by its master but does not end at it: GemPy computes it on both "
                  "sides of the master. Every fault, master or secondary, is its own GemPy fault group, and the "
                  "tree order is the GemPy order.")


class DraftError(ValueError):
    """An edit the draft refuses; the message says why."""


def _name(value):
    return db.normalize_name(value)


def _key(value):
    return db.name_key(value)


# =====================================================================================
# Draft: the editing logic, without Qt
# =====================================================================================
class DatabaseDraft:
    """A copy of the definition being edited.  Every method changes it in place."""

    def __init__(self, database):
        schema, horizons, units, kinematics, colors = copy.deepcopy((
            database.schema, list(database.horizons), list(database.units),
            dict(getattr(database, "element_kinematics", {}) or {}),
            dict(getattr(database, "element_colors", {}) or {}),
        ))
        self.schema = schema
        self.horizons = horizons
        self.units = units
        self.kinematics = kinematics
        self.colors = colors  # DB-02b: colour of each fault, by element UID
        self.fault_order: list[str] = []
        self.strat_order: list[str] = []
        self._init_orders()

    # ---- state for undo ----------------------------------------------------------
    def state(self):
        return copy.deepcopy((self.schema, self.horizons, self.units, self.kinematics, self.colors,
                              self.fault_order, self.strat_order))

    def restore(self, state):
        (self.schema, self.horizons, self.units, self.kinematics, self.colors,
         self.fault_order, self.strat_order) = copy.deepcopy(state)

    # ---- lookups -------------------------------------------------------------------
    def group(self, uid):
        return next((item for item in self.schema.groups if item.uid == uid), None)

    def element(self, uid):
        return next((item for item in self.schema.elements if item.uid == uid), None)

    def horizon(self, uid):
        return next((item for item in self.horizons if item.uid == uid), None)

    def unit(self, uid):
        return next((item for item in self.units if item.uid == uid), None) or \
            next((item for item in self.schema.units if item.uid == uid), None)

    def fault_group_uids(self):
        return {group.uid for group in self.schema.groups if group.is_fault}

    def is_fault(self, element):
        return element is not None and element.group_uid in self.fault_group_uids()

    def faults(self):
        return [self.element(uid) for uid in self.fault_order if self.element(uid) is not None]

    def parent_of(self, uid):
        """The master of a secondary fault, or None (also for a pointer that is not valid)."""
        element = self.element(uid)
        parent_uid = element.parent_element_uid if element is not None else None
        if not parent_uid or parent_uid == uid:
            return None
        parent = self.element(parent_uid)
        if parent is None or not self.is_fault(parent):
            return None
        grand = parent.parent_element_uid
        if grand and grand != parent.uid and self.is_fault(self.element(grand)):
            return None  # only two levels
        return parent_uid

    def masters(self):
        return [uid for uid in self.fault_order if self.parent_of(uid) is None]

    def secondaries(self, master_uid):
        return [uid for uid in self.fault_order if self.parent_of(uid) == master_uid]

    def strat_groups(self):
        return [self.group(uid) for uid in self.strat_order if self.group(uid) is not None]

    def group_members(self, group_uid):
        return [element for element in self.schema.elements if element.group_uid == group_uid]

    def in_schema(self, unit):
        return any(item is unit or item.uid == unit.uid for item in self.schema.units)

    def unit_element(self, unit):
        return self.element(unit.element_uid) if unit is not None and unit.element_uid else None

    def unit_group(self, unit):
        if unit is None or not self.in_schema(unit):
            return None
        group = self.group(unit.group_uid)
        return group if group is not None and not group.is_fault else None

    def is_modelled(self, unit):
        element = self.unit_element(unit)
        return self.in_schema(unit) and element is not None and bool(element.is_active) and \
            self.unit_group(unit) is not None

    def units_of_group(self, group_uid):
        """Units (listed ones first) that belong to ``group_uid``."""
        result = []
        for unit in list(self.units) + [item for item in self.schema.units if item not in self.units]:
            if unit.group_uid == group_uid and self.in_schema(unit) and unit not in result:
                result.append(unit)
        return result

    def relation(self, source_group_uid, target_group_uid):
        return next((item for item in self.schema.fault_relations
                     if item.fault_group_uid == source_group_uid and item.target_group_uid == target_group_uid), None)

    def offsets(self, source_group_uid, target_group_uid):
        relation = self.relation(source_group_uid, target_group_uid)
        return relation is not None and bool(relation.enabled)

    def basement_unit_name(self):
        rows = [{"name": unit.name, "bottom_horizon": unit.bottom_horizon} for unit in self.units]
        return basement_unit_name(rows)

    # ---- orders --------------------------------------------------------------------
    def _init_orders(self):
        groups = sorted(self.schema.groups, key=lambda item: (item.stack_order or 0, item.name, item.uid))
        rank = {group.uid: index for index, group in enumerate(groups)}
        faults = [element for element in self.schema.elements if self.is_fault(element)]
        faults.sort(key=lambda item: (rank.get(item.group_uid, 0), item.order_in_group or 0, item.name, item.uid))
        self.fault_order = [element.uid for element in faults]
        self._reorder_faults()
        self.strat_order = [group.uid for group in groups if not group.is_fault]

    def _reorder_faults(self):
        """Keep the order pre-order: each master, then its secondary faults."""
        order = [uid for uid in self.fault_order if self.is_fault(self.element(uid))]
        order += [element.uid for element in self.schema.elements if self.is_fault(element) and element.uid not in order]
        result = []
        for uid in order:
            if self.parent_of(uid) is None:
                result.append(uid)
                result.extend(child for child in order if self.parent_of(child) == uid)
        self.fault_order = result

    def _apply_orders(self):
        """Stack orders from the tree (faults) and the groups list (stratigraphy).

        The slots the existing groups hold keep their kind (fault or stratigraphic), so a
        definition that is not reordered keeps its GemPy order.  A new fault takes a slot
        after the last fault, a new stratigraphic group one at the end.
        """
        groups = sorted(self.schema.groups, key=lambda item: (item.stack_order or 0, item.name, item.uid))
        kinds = ["F" if group.is_fault else "S" for group in groups if (group.stack_order or 0) < NEW_ORDER]
        fault_sequence = []
        for element in self.faults():
            if element.group_uid not in fault_sequence:
                fault_sequence.append(element.group_uid)
        fault_sequence += [group.uid for group in groups if group.is_fault and group.uid not in fault_sequence]
        strat_sequence = [uid for uid in self.strat_order if self.group(uid) is not None and not self.group(uid).is_fault]
        strat_sequence += [group.uid for group in groups if not group.is_fault and group.uid not in strat_sequence]
        self.strat_order = list(strat_sequence)
        extra = len(fault_sequence) - kinds.count("F")
        if extra > 0:
            position = (len(kinds) - kinds[::-1].index("F")) if "F" in kinds else 0
            kinds[position:position] = ["F"] * extra
        while kinds.count("F") > len(fault_sequence):
            del kinds[len(kinds) - 1 - kinds[::-1].index("F")]
        extra = len(strat_sequence) - kinds.count("S")
        kinds += ["S"] * max(0, extra)
        while kinds.count("S") > len(strat_sequence):
            del kinds[len(kinds) - 1 - kinds[::-1].index("S")]
        faults, strats = iter(fault_sequence), iter(strat_sequence)
        for order, kind in enumerate(kinds):
            self.group(next(faults) if kind == "F" else next(strats)).stack_order = order
        for group_uid in fault_sequence:
            members = [uid for uid in self.fault_order if self.element(uid).group_uid == group_uid]
            for position, uid in enumerate(members):
                self.element(uid).order_in_group = position

    def gempy_order(self):
        """Groups in the order GemPy gets them (applies the orders to the draft)."""
        self._apply_orders()
        return sorted(self.schema.groups, key=lambda item: (item.stack_order, item.name, item.uid))

    def to_database(self):
        self._reorder_faults()
        self._apply_orders()
        database = db.WorkspaceDatabase(
            schema=copy.deepcopy(self.schema), horizons=copy.deepcopy(self.horizons), units=[],
            element_kinematics={uid: value for uid, value in self.kinematics.items()
                                if value and self.element(uid) is not None},
            element_colors={uid: value for uid, value in self.colors.items()
                            if value and self.element(uid) is not None},
        )
        by_uid = {unit.uid: unit for unit in database.schema.units}
        database.units = [by_uid.get(unit.uid) or copy.deepcopy(unit) for unit in self.units]
        return db.canonical_database(database)

    def renames_against(self, saved):
        """``[(uid, old name, new name)]`` of saved horizons, units and faults whose name changed."""
        old = {}
        for item in saved.horizons:
            old[item.uid] = item.name
        for unit in saved.all_units():
            old.setdefault(unit.uid, unit.name)
        for element in saved.faults():
            old.setdefault(element.uid, element.name)
        current = {item.uid: item.name for item in self.horizons}
        for unit in list(self.units) + list(self.schema.units):
            current.setdefault(unit.uid, unit.name)
        for element in self.faults():
            current.setdefault(element.uid, element.name)
        return [(uid, old[uid], name) for uid, name in current.items()
                if uid in old and _name(old[uid]) != _name(name)]

    # ---- names -----------------------------------------------------------------------
    def _unique(self, base, taken):
        taken = {_key(value) for value in taken}
        name, suffix = base, 2
        while _key(name) in taken:
            name, suffix = f"{base} {suffix}", suffix + 1
        return name

    def _check_name(self, name, taken, what):
        name = _name(name)
        if not name:
            raise DraftError(_tr("A {0} needs a name.").format(what))
        if _key(name) in {_key(value) for value in taken}:
            raise DraftError(_tr("There is already a {0} named '{1}'.").format(what, name))
        return name

    def _all_unit_names(self, except_uid=None):
        names = [unit.name for unit in self.units if unit.uid != except_uid]
        names += [unit.name for unit in self.schema.units
                  if unit.uid != except_uid and unit not in self.units and not self.is_fault(self.unit_element(unit))]
        return names

    # ---- horizons --------------------------------------------------------------------
    def add_horizon(self, name=None, color=db.DEFAULT_HORIZON_COLOR, width=2.0):
        name = self._check_name(name or self._unique(_tr("New Horizon"), [h.name for h in self.horizons]),
                                [h.name for h in self.horizons], _tr("horizon"))
        horizon = db.ModelHorizon(name=name, color=color, width=float(width), order=len(self.horizons))
        self.horizons.append(horizon)
        return horizon.uid

    def rename_horizon(self, uid, name):
        horizon = self.horizon(uid)
        name = self._check_name(name, [h.name for h in self.horizons if h.uid != uid], _tr("horizon"))
        old = horizon.name
        horizon.name = name
        for unit in list(self.units) + list(self.schema.units):  # the units name their bottom horizon
            if _key(unit.bottom_horizon) == _key(old) and old:
                unit.bottom_horizon = name

    def set_horizon_style(self, uid, color=None, width=None):
        horizon = self.horizon(uid)
        if color is not None:
            horizon.color = str(color)
        if width is not None:
            horizon.width = float(width)

    def set_horizon_gempy(self, uid, on):
        """The "GemPy" flag of a horizon: off = its lines are not GemPy inputs."""
        self.horizon(uid).model_in_gempy = bool(on)

    def remove_horizon(self, uid):
        """Remove a horizon; units that had it as bottom horizon lose it. Returns their names."""
        horizon = self.horizon(uid)
        self.horizons = [item for item in self.horizons if item.uid != uid]
        cleared = []
        for unit in list(self.units) + list(self.schema.units):
            if horizon is not None and _key(unit.bottom_horizon) == _key(horizon.name):
                unit.bottom_horizon = ""
                if unit.name not in cleared:
                    cleared.append(unit.name)
        return cleared

    def move_horizon(self, uid, step):
        _move(self.horizons, next(i for i, h in enumerate(self.horizons) if h.uid == uid), step)

    # ---- units -------------------------------------------------------------------
    def add_unit(self, name=None, bottom_horizon="", color=db.DEFAULT_UNIT_COLOR):
        name = self._check_name(name or self._unique(_tr("New Unit"), self._all_unit_names()),
                                self._all_unit_names(), _tr("unit"))
        unit = db.ModelUnit(name=name, group_uid="", element_uid=None, color=color,
                            bottom_horizon=normalize_bottom_horizon(bottom_horizon), unit_order=len(self.units))
        self.units.append(unit)
        return unit.uid

    def rename_unit(self, uid, name):
        unit = self.unit(uid)
        unit.name = self._check_name(name, self._all_unit_names(except_uid=uid), _tr("unit"))

    def set_unit_field(self, uid, field_name, value):
        unit = self.unit(uid)
        if field_name == "bottom_horizon":
            value = normalize_bottom_horizon(value)
        elif field_name in ("velocity_v0", "velocity_k"):
            value = parse_velocity(value)
        elif field_name in ("age_notes", "average_thickness", "color"):
            value = str(value or "").strip()
        else:
            raise DraftError(f"Unknown unit field {field_name}")
        setattr(unit, field_name, value)

    def move_unit(self, uid, step):
        _move(self.units, next(i for i, u in enumerate(self.units) if u.uid == uid), step)

    def remove_unit(self, uid):
        unit = self.unit(uid)
        if unit is None:
            return
        self.units = [item for item in self.units if item.uid != uid]
        element = self.unit_element(unit)
        self.schema.units = [item for item in self.schema.units if item.uid != uid]
        if element is not None and not self.is_fault(element) and \
                not any(item.element_uid == element.uid for item in self.schema.units):
            group_uid = element.group_uid
            self.schema.elements = [item for item in self.schema.elements if item.uid != element.uid]
            self._drop_group_if_empty(group_uid)

    # ---- units in GemPy ------------------------------------------------------------
    def set_unit_modelled(self, uid, modelled):
        unit = self.unit(uid)
        element = self.unit_element(unit)
        if modelled:
            if not self.in_schema(unit):
                self.schema.units.append(unit)
            group = self.unit_group(unit)
            if element is None or self.is_fault(element):
                if group is None:
                    group = self.group(self.new_group(unit.name, unique=True))
                names = {_key(item.name) for item in self.schema.elements}
                surface = unit.bottom_horizon if unit.bottom_horizon and _key(unit.bottom_horizon) not in names else unit.name
                element = db.ModelElement(name=self._unique(surface, [item.name for item in self.schema.elements]),
                                          group_uid=group.uid, order_in_group=len(self.group_members(group.uid)))
                self.schema.elements.append(element)
                unit.element_uid = element.uid
            elif group is None:
                group = self.group(element.group_uid) or self.group(self.new_group(unit.name, unique=True))
            unit.group_uid = group.uid
            element.group_uid = group.uid
            element.is_active = True
            group.is_active = True
        elif element is not None:
            element.is_active = False
            group = self.group(element.group_uid)
            if group is not None:
                group.is_active = any(item.is_active for item in self.group_members(group.uid))

    def new_group(self, name, unit_uid=None, unique=False):
        taken = [group.name for group in self.schema.groups]
        name = self._check_name(self._unique(_name(name), taken) if unique and _name(name) else name, taken,
                                _tr("group"))
        group = db.ModelGroup(name=name, stack_order=NEW_ORDER + len(self.schema.groups), gempy_relation="ERODE")
        self.schema.groups.append(group)
        position = len(self.strat_order)
        if self.strat_order and (self.group(self.strat_order[-1]).gempy_relation == "BASEMENT"):
            position -= 1  # the basement stays the oldest group
        self.strat_order.insert(position, group.uid)
        if unit_uid:
            self.set_unit_group(unit_uid, group.uid)
        return group.uid

    def rename_group(self, group_uid, name):
        group = self.group(group_uid)
        group.name = self._check_name(name, [item.name for item in self.schema.groups if item.uid != group_uid],
                                      _tr("group"))

    def set_unit_group(self, uid, group_uid):
        unit = self.unit(uid)
        group = self.group(group_uid)
        if group is None or group.is_fault:
            raise DraftError(_tr("Choose a stratigraphic group."))
        if not self.is_modelled(unit) and self.unit_element(unit) is None:
            unit.group_uid = group_uid
            self.set_unit_modelled(uid, True)
            return
        element = self.unit_element(unit)
        old_group = element.group_uid
        if old_group == group_uid:
            return
        element.group_uid = group_uid
        element.order_in_group = len(self.group_members(group_uid))
        for item in self.schema.units:
            if item.element_uid == element.uid:
                item.group_uid = group_uid
        group.is_active = group.is_active or element.is_active
        self._drop_group_if_empty(old_group)

    def _drop_group_if_empty(self, group_uid):
        group = self.group(group_uid)
        if group is None or group.is_fault or self.group_members(group_uid):
            return
        self._remove_group(group_uid)

    def _remove_group(self, group_uid):
        self.schema.groups = [item for item in self.schema.groups if item.uid != group_uid]
        self.schema.fault_relations = [item for item in self.schema.fault_relations
                                       if group_uid not in (item.fault_group_uid, item.target_group_uid)]
        self.schema.chronology = [item for item in self.schema.chronology
                                  if group_uid not in (item.source_uid, item.target_uid)]
        self.schema.semantic_relations = [item for item in self.schema.semantic_relations
                                          if group_uid not in (item.source_uid, item.target_uid)]
        self.strat_order = [uid for uid in self.strat_order if uid != group_uid]

    def set_group_relation(self, group_uid, relation):
        if relation not in dict(STACK_RELATIONS):
            raise DraftError(f"Unknown stack relation {relation}")
        self.group(group_uid).gempy_relation = relation

    def set_group_field(self, group_uid, field_name, value):
        if field_name not in ("kernel_range_m", "geological_type", "parent_event_id", "is_active"):
            raise DraftError(f"Unknown group field {field_name}")
        setattr(self.group(group_uid), field_name, value)

    def move_strat_group(self, group_uid, step):
        _move(self.strat_order, self.strat_order.index(group_uid), step)

    def set_element_field(self, element_uid, field_name, value):
        if field_name not in ("name", "surface_points_nugget", "orientations_nugget", "polarity", "role"):
            raise DraftError(f"Unknown element field {field_name}")
        element = self.element(element_uid)
        if field_name == "name":
            value = self._check_name(value, [item.name for item in self.schema.elements if item.uid != element_uid],
                                     _tr("GemPy surface"))
        setattr(element, field_name, value)

    # ---- fault relations ---------------------------------------------------------------
    def set_offsets(self, fault_uid, target_group_uid, on):
        """The fault ``fault_uid`` offsets (or not) the group ``target_group_uid``."""
        fault = self.element(fault_uid)
        source = fault.group_uid
        if source == target_group_uid:
            raise DraftError(_tr("A fault cannot offset itself."))
        master = self.parent_of(fault_uid)
        if on and master is not None and self.element(master).group_uid == target_group_uid:
            raise DraftError(_tr("A secondary fault never offsets its master fault."))
        if on and self.group(source).fault_passive:
            raise DraftError(_tr("A passive fault offsets nothing."))
        relation = self.relation(source, target_group_uid)
        if on:
            if relation is None:
                self.schema.fault_relations.append(db.FaultRelation(source, target_group_uid))
            else:
                relation.enabled = True
        elif relation is not None:
            self.schema.fault_relations = [item for item in self.schema.fault_relations if item is not relation]

    def set_group_cut_by(self, group_uid, fault_uid, on):
        self.set_offsets(fault_uid, group_uid, on)

    # ---- faults --------------------------------------------------------------------
    def fault_names(self, except_uid=None):
        return [element.name for element in self.schema.elements if element.uid != except_uid]

    def add_fault(self, name=None, master_uid=None):
        name = self._check_name(name or self._unique(_tr("New fault"), self.fault_names()), self.fault_names(),
                                _tr("fault"))
        master = self.element(master_uid) if master_uid else None
        uid = add_fault_to_schema(self.schema, name, is_active=bool(master.is_active) if master else False)
        group = self.group(self.element(uid).group_uid)
        group.stack_order = NEW_ORDER + len(self.schema.groups)
        if master is None:
            self.fault_order.append(uid)
        else:
            position = self.fault_order.index(master.uid) + 1 + len(self.secondaries(master.uid))
            self.fault_order.insert(position, uid)
            self.make_secondary(uid, master.uid)
        # DB-02b: a new secondary fault starts with its master's colour, a new master takes the next
        # colour of the palette
        self.colors[uid] = self.colors.get(master.uid) if master is not None and self.colors.get(master.uid) \
            else db.next_fault_color(self.colors.values())
        self._reorder_faults()
        return uid

    def rename_fault(self, uid, name):
        element = self.element(uid)
        old = element.name
        element.name = self._check_name(name, self.fault_names(except_uid=uid), _tr("fault"))
        for unit in self.schema.units:
            if unit.element_uid == uid and _key(unit.name) == _key(old):
                unit.name = element.name
        # its GemPy group carries the fault name too (every fault is its own group): "<fault>_series";
        # a group named exactly as the old fault (older workspaces) takes the new name as it is
        group = self.group(element.group_uid)
        if group is not None and len(self.group_members(group.uid)) == 1:
            taken = [item.name for item in self.schema.groups if item.uid != group.uid]
            if _key(group.name) == _key(old) and _key(element.name) not in {_key(item) for item in taken}:
                group.name = element.name
            else:
                db.sync_fault_group_names(self.schema)

    def remove_fault(self, uid):
        element = self.element(uid)
        if element is None:
            return
        for child in self.secondaries(uid):
            self.make_master(child)
        group_uid = element.group_uid
        self.schema.elements = [item for item in self.schema.elements if item.uid != uid]
        self.schema.units = [item for item in self.schema.units if item.element_uid != uid]
        self.kinematics.pop(uid, None)
        self.colors.pop(uid, None)
        self.fault_order = [item for item in self.fault_order if item != uid]
        if not self.group_members(group_uid):
            self._remove_group(group_uid)

    def fault_group(self, uid):
        element = self.element(uid)
        return self.group(element.group_uid) if element is not None else None

    def shares_group(self, uid):
        """Other faults of the same GemPy group (a group the migration kept with several faults)."""
        element = self.element(uid)
        return [item for item in self.group_members(element.group_uid) if item.uid != uid] if element else []

    def split_fault_group(self, uid):
        """Give a fault of a shared group a group of its own, with the same properties and relations."""
        element = self.element(uid)
        old = self.group(element.group_uid)
        if not self.shares_group(uid):
            return old.uid
        names = [group.name for group in self.schema.groups]
        new = copy.deepcopy(old)
        new.uid = db.new_uid()
        new.name = self._unique(f"{element.name}_series", names)
        new.stack_order = old.stack_order
        self.schema.groups.append(new)
        relations = []
        for relation in self.schema.fault_relations:
            if relation.fault_group_uid == old.uid:
                relations.append(db.FaultRelation(new.uid, relation.target_group_uid, relation.relation_type,
                                                  relation.enabled, relation.source, relation.confidence, relation.notes))
            if relation.target_group_uid == old.uid and relation.fault_group_uid != old.uid:
                relations.append(db.FaultRelation(relation.fault_group_uid, new.uid, relation.relation_type,
                                                  relation.enabled, relation.source, relation.confidence, relation.notes))
        self.schema.fault_relations.extend(relations)
        element.group_uid = new.uid
        for unit in self.schema.units:
            if unit.element_uid == uid:
                unit.group_uid = new.uid
        return new.uid

    def make_secondary(self, uid, master_uid):
        """Make ``uid`` a secondary fault of ``master_uid``, with the defaults of a fault system."""
        if uid == master_uid:
            raise DraftError(_tr("A fault cannot be its own master."))
        if self.secondaries(uid):
            raise DraftError(_tr("'{0}' has secondary faults: make them masters or move them first.").format(
                self.element(uid).name))
        if self.parent_of(master_uid) is not None:
            raise DraftError(_tr("'{0}' is a secondary fault: a secondary fault cannot have secondary faults.").format(
                self.element(master_uid).name))
        fault, master = self.element(uid), self.element(master_uid)
        if fault.group_uid == master.group_uid:
            raise DraftError(_tr("'{0}' and '{1}' share one GemPy group: split it first.").format(fault.name, master.name))
        fault.parent_element_uid = master_uid
        fault.is_main = False
        source, target = fault.group_uid, master.group_uid
        sibling_groups = {self.element(item).group_uid for item in self.secondaries(master_uid) if item != uid}
        relations = [item for item in self.schema.fault_relations
                     if item.fault_group_uid != source and not (item.fault_group_uid in sibling_groups
                                                                and item.target_group_uid == source)]
        for relation in self.schema.fault_relations:  # the master's relations, copied
            if relation.fault_group_uid == target and relation.enabled and \
                    relation.target_group_uid not in (source, target) and relation.target_group_uid not in sibling_groups:
                relations.append(db.FaultRelation(source, relation.target_group_uid))
        if not any(item.fault_group_uid == target and item.target_group_uid == source for item in relations):
            relations.append(db.FaultRelation(target, source))  # the master offsets its secondary fault
        self.schema.fault_relations = relations
        master_group, group = self.group(target), self.group(source)
        for name in ("fault_passive", "fault_cut_at_tips", "fault_tip_extension_m", "fault_corridor_m", "kernel_range_m"):
            setattr(group, name, getattr(master_group, name))
        if group.fault_passive:
            self.schema.fault_relations = [item for item in self.schema.fault_relations if item.fault_group_uid != source]
        fault.polarity = master.polarity
        if master_uid in self.kinematics:
            self.kinematics[uid] = self.kinematics[master_uid]
        else:
            self.kinematics.pop(uid, None)
        self._reorder_faults()

    def make_master(self, uid):
        element = self.element(uid)
        old_master = self.parent_of(uid)
        element.parent_element_uid = None
        element.is_main = True
        if old_master is not None:  # right after the block of its old master
            order = [item for item in self.fault_order if item != uid]
            block_end = order.index(old_master) + 1 + len([item for item in order if self.parent_of(item) == old_master])
            order.insert(block_end, uid)
            self.fault_order = order
        self._reorder_faults()

    def move_fault(self, uid, step):
        """Move a fault among its siblings (masters with their secondary faults)."""
        parent = self.parent_of(uid)
        siblings = self.masters() if parent is None else self.secondaries(parent)
        index = siblings.index(uid)
        target = index + int(step)
        if not 0 <= target < len(siblings):
            return
        siblings[index], siblings[target] = siblings[target], siblings[index]
        if parent is None:
            self.fault_order = [item for master in siblings for item in [master] + self.secondaries(master)]
        else:
            others = [item for item in self.fault_order if item not in siblings]
            position = others.index(parent) + 1
            self.fault_order = others[:position] + siblings + others[position:]
        self._reorder_faults()

    def apply_fault_structure(self, structure):
        """Apply a tree (``[(master uid, [secondary uids])]``) as the user dropped it.

        Raises :class:`DraftError` (nothing changed) when the drop breaks a rule.
        """
        before = self.state()
        try:
            seen = [uid for master, children in structure for uid in [master] + list(children)]
            if sorted(seen) != sorted(self.fault_order):
                raise DraftError(_tr("The tree does not hold every fault once."))
            for master, children in structure:
                if self.parent_of(master) is not None:
                    self.make_master(master)
            for master, children in structure:
                for child in children:
                    if self.parent_of(child) != master:
                        if self.parent_of(child) is not None:
                            self.make_master(child)
                        self.make_secondary(child, master)
            self.fault_order = seen
            self._reorder_faults()
        except Exception:
            self.restore(before)
            raise

    def set_fault_active(self, uid, active, include_secondaries=False):
        targets = [uid] + (self.secondaries(uid) if include_secondaries else [])
        for item in targets:
            element = self.element(item)
            element.is_active = bool(active)
            group = self.group(element.group_uid)
            group.is_active = any(member.is_active for member in self.group_members(group.uid))

    def set_fault_property(self, uid, field_name, value):
        """Group properties of a fault (shared with the faults of the same GemPy group)."""
        if field_name not in ("fault_passive", "fault_cut_at_tips", "fault_tip_extension_m", "fault_corridor_m",
                              "kernel_range_m"):
            raise DraftError(f"Unknown fault field {field_name}")
        group = self.fault_group(uid)
        setattr(group, field_name, value)
        if field_name == "fault_passive" and value:  # a passive fault offsets nothing
            self.schema.fault_relations = [item for item in self.schema.fault_relations
                                           if item.fault_group_uid != group.uid]

    def set_kinematics(self, uid, value):
        if not value or value == db.KINEMATICS_OPTIONS[0]:
            self.kinematics.pop(uid, None)
        else:
            self.kinematics[uid] = str(value)

    def set_finite_fault(self, uid, on):
        """F-02: "Finite fault (experimental)" of one fault (per fault, not shared with its GemPy group)."""
        element = self.element(uid)
        if element is None or not self.is_fault(element):
            raise DraftError(_tr("Select a fault first."))
        element.finite_fault = bool(on)

    def fault_color(self, uid):
        """Colour of a fault of the draft (grey when it has none)."""
        return str(self.colors.get(uid) or db.FAULT_FALLBACK_COLOR)

    def set_fault_color(self, uid, color):
        if self.element(uid) is None:
            raise DraftError(_tr("Select a fault first."))
        self.colors[uid] = str(color)

    def cut_to_all_faults(self, cut, extension_m, corridor_m):
        for group in self.schema.groups:
            if group.is_fault:
                group.fault_cut_at_tips, group.fault_tip_extension_m, group.fault_corridor_m = cut, extension_m, corridor_m

    # ---- checks for the preview ----------------------------------------------------
    def warnings(self):
        result = []
        position = {group.uid: index for index, group in enumerate(self.gempy_order())}
        names = {group.uid: group.name for group in self.schema.groups}
        for element in self.faults():
            names[element.group_uid] = element.name
        for relation in self.schema.fault_relations:
            if not relation.enabled or relation.fault_group_uid not in position or relation.target_group_uid not in position:
                continue
            if position[relation.target_group_uid] < position[relation.fault_group_uid]:
                result.append(_tr("'{0}' offsets '{1}', which comes before it: GemPy offsets only what comes after "
                                  "a fault. Move '{0}' up.").format(names[relation.fault_group_uid],
                                                                     names[relation.target_group_uid]))
        for uid in self.fault_order:
            master = self.parent_of(uid)
            if master and self.offsets(self.element(uid).group_uid, self.element(master).group_uid):
                result.append(_tr("Secondary fault '{0}' offsets its master '{1}'.").format(
                    self.element(uid).name, self.element(master).name))
        for element in self.faults():
            if self.shares_group(element.uid) and element.uid == self.group_members(element.group_uid)[0].uid:
                result.append(_tr("Faults {0} share one GemPy group (kept by the migration): split it to set them "
                                  "one by one.").format(", ".join(item.name for item in self.group_members(element.group_uid))))
        for element in self.faults():
            group = self.group(element.group_uid)
            if getattr(element, "finite_fault", False) and group is not None and group.fault_passive:
                result.append(_tr("'{0}' is set as a finite fault (experimental) but is passive: it offsets nothing, "
                                  "so the setting has no effect.").format(element.name))
        return result


def _move(items, index, step):
    target = index + int(step)
    if 0 <= target < len(items):
        items[index], items[target] = items[target], items[index]
        return True
    return False
