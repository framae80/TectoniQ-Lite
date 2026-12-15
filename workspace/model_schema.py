"""Persistent geological domain model, deliberately independent from GemPy.

GemPy objects are runtime products of the adapter and must never be written as a
workspace format.  The model below is intentionally free of QGIS imports too.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any
from uuid import uuid4


GEMPY_RELATIONS = frozenset(("ERODE", "ONLAP", "FAULT", "BASEMENT"))
LEGACY_RELATIONS = frozenset(("HETEROPYC", "INTRUSION"))


def new_uid() -> str:
    return str(uuid4())


def _known(cls, row: dict) -> dict:
    """Keep only the fields ``cls`` defines, so a schema saved by a newer release still loads."""
    names = {item.name for item in fields(cls)}
    return {key: value for key, value in dict(row).items() if key in names}


def _migrate_group(row: dict) -> dict:
    """2026-11-10: the fault mesh buffer (``fault_extent_m``) became a cut at the trace tips."""
    row = dict(row or {})
    if row.get("fault_extent_m") and "fault_cut_at_tips" not in row:
        row["fault_cut_at_tips"] = True
    return row


@dataclass
class ModelGroup:
    uid: str = field(default_factory=new_uid)
    name: str = ""
    geological_type: str = "stratiform_sequence"
    stack_order: int = 0
    gempy_relation: str | None = "ERODE"
    is_fault: bool = False
    is_active: bool = True
    parent_event_id: str | None = None
    kernel_range_m: float | None = None  # GemPy kernel range for this group, metres; None = model default
    # faults only: a passive fault offsets no group (GemPy OFFSET_NONE; its surface and fault block are still computed)
    fault_passive: bool = False
    # faults only: cut the fault MESH at the two tips of its trace (post-processing, see fault_extent.py); the tip
    # planes are moved outwards by fault_tip_extension_m. False = GemPy's infinite surface
    fault_cut_at_tips: bool = False
    fault_tip_extension_m: float = 0.0
    # with the tips cut: keep only the mesh within this distance of the fault's own plane (trace + measured dip);
    # 0 = no limit across strike
    fault_corridor_m: float = 500.0


@dataclass
class ModelElement:
    uid: str = field(default_factory=new_uid)
    name: str = ""
    group_uid: str = ""
    role: str = "contact"
    order_in_group: int = 0
    polarity: int | None = None
    surface_points_nugget: float | None = None
    orientations_nugget: float | None = None
    is_active: bool = True
    # Fault systems (DB-01): a secondary fault names its master here; empty for a master fault and for
    # every non-fault element. ``is_main`` marks the master fault of a system.
    parent_element_uid: str | None = None
    is_main: bool = False
    # faults only (F-02, 2026-11-15): "Finite fault (experimental)". GemPy tapers the OFFSET of this fault to zero
    # beyond the tips of its trace (finite_faults.py); its surface, fault block and mesh stay infinite. Off by default.
    finite_fault: bool = False


@dataclass
class ModelUnit:
    uid: str = field(default_factory=new_uid)
    name: str = ""
    group_uid: str = ""
    element_uid: str | None = None
    relative_age: str | None = None
    lithology: str | None = None
    color: str | None = None
    source: str | None = None
    confidence: str | float | None = None
    is_active: bool = True
    # Fields of the units table of the Workspace tab (DB-01). ``unit_order`` is the row of the unit in that
    # table; None = the unit is not listed there (e.g. the unit of a fault element).
    unit_order: int | None = None
    bottom_horizon: str = ""
    average_thickness: str = ""
    age_notes: str = ""
    velocity_v0: float | None = None
    velocity_k: float | None = None


@dataclass
class ModelHorizon:
    """One horizon of the horizons list (DB-01): a line object that may exist without being a unit base."""
    uid: str = field(default_factory=new_uid)
    name: str = ""
    color: str = "#00ff00"
    width: float = 2.0
    order: int = 0
    # "GemPy" flag of the horizons table (2026-11-15): False = the lines of this horizon are not GemPy inputs
    model_in_gempy: bool = True

    @classmethod
    def from_dict(cls, value: dict | None) -> "ModelHorizon":
        return cls(**_known(cls, value or {}))


@dataclass
class SemanticRelation:
    source_uid: str
    target_uid: str
    relation_type: str
    source: str = "user"
    confidence: str | float | None = None


@dataclass
class FaultRelation:
    fault_group_uid: str
    target_group_uid: str
    relation_type: str = "offsets"
    enabled: bool = True
    source: str = "user"
    confidence: str | float | None = None
    notes: str = ""


@dataclass
class GeologicalModelSchema:
    schema_version: int = 2
    groups: list[ModelGroup] = field(default_factory=list)
    elements: list[ModelElement] = field(default_factory=list)
    units: list[ModelUnit] = field(default_factory=list)
    chronology: list[SemanticRelation] = field(default_factory=list)
    fault_relations: list[FaultRelation] = field(default_factory=list)
    semantic_relations: list[SemanticRelation] = field(default_factory=list)
    propagation_rules: list[dict[str, Any]] = field(default_factory=list)
    data_mappings: list[dict[str, Any]] = field(default_factory=list)
    legacy_migration: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def normalize_orders(self) -> None:
        """Make persisted stack and element orders deterministic and contiguous."""
        ordered_groups = sorted(self.groups, key=lambda row: (row.stack_order, row.name, row.uid))
        for order, group in enumerate(ordered_groups):
            group.stack_order = order
            members = sorted(
                (element for element in self.elements if element.group_uid == group.uid),
                key=lambda row: (row.order_in_group, row.name, row.uid),
            )
            for element_order, element in enumerate(members):
                element.order_in_group = element_order

    @classmethod
    def from_dict(cls, value: dict[str, Any] | None) -> "GeologicalModelSchema":
        value = value or {}
        return cls(
            schema_version=int(value.get("schema_version", 2) or 2),
            groups=[ModelGroup(**_known(ModelGroup, _migrate_group(row))) for row in value.get("groups", []) or []],
            elements=[ModelElement(**_known(ModelElement, row)) for row in value.get("elements", []) or []],
            units=[ModelUnit(**_known(ModelUnit, row)) for row in value.get("units", []) or []],
            chronology=[SemanticRelation(**_known(SemanticRelation, row)) for row in value.get("chronology", []) or []],
            fault_relations=[FaultRelation(**_known(FaultRelation, row)) for row in value.get("fault_relations", []) or []],
            semantic_relations=[SemanticRelation(**_known(SemanticRelation, row)) for row in value.get("semantic_relations", []) or []],
            propagation_rules=list(value.get("propagation_rules", []) or []),
            data_mappings=list(value.get("data_mappings", []) or []),
            legacy_migration=dict(value.get("legacy_migration", {}) or {}),
        )


def schema_from_legacy(units_scheme: list[dict] | None, legacy_schema: dict | None) -> GeologicalModelSchema:
    """Create the initial UUID-based model without assigning geological meaning."""
    legacy_rows = {str(row.get("unit") or "").strip(): row for row in (legacy_schema or {}).get("relations", []) or []}
    schema = GeologicalModelSchema()
    groups_by_name: dict[str, ModelGroup] = {}
    for order, unit_row in enumerate(units_scheme or []):
        name = str(unit_row.get("name") or "").strip()
        if not name:
            continue
        row = legacy_rows.get(name, {})
        group_name = str(row.get("group") or unit_row.get("gempy_group") or name).strip() or name
        relation = row.get("relation", unit_row.get("gempy_relation", "ERODE"))
        relation = str(relation).upper() if relation else None
        group = groups_by_name.get(group_name)
        if group is None:
            group = ModelGroup(
                name=group_name,
                stack_order=int(row.get("level", order) or order),
                gempy_relation=relation if relation in GEMPY_RELATIONS else None,
                is_fault=relation == "FAULT",
            )
            groups_by_name[group_name] = group
            schema.groups.append(group)
        element = ModelElement(name=name, group_uid=group.uid, order_in_group=order)
        schema.elements.append(element)
        schema.units.append(ModelUnit(
            name=name,
            group_uid=group.uid,
            element_uid=element.uid,
            relative_age=str(unit_row.get("age_notes") or "") or None,
            color=str(unit_row.get("color") or "") or None,
        ))
    return schema
