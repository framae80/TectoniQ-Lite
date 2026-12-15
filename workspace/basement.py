"""Naming of the implicit GemPy basement after a Workspace unit.

GemPy appends a structural element called ``basement`` below the last
structural group; it is not part of the TectoniQ schema and cannot be renamed
in GemPy.  A Workspace unit whose bottom horizon is "None (Basement)" (stored
as an empty bottom horizon) is the geological unit filling that volume, e.g. a
deepest outcropping unit with no mapped base.  Display and export code relabel
GemPy's ``basement`` with that unit's name; GemPy itself is left unchanged.
"""

BASEMENT_BOTTOM_LABEL = "None (Basement)"
# Earlier releases used an Italian label in the Workspace unit table.
LEGACY_BASEMENT_BOTTOM_LABELS = ("Nessuno (Basamento)",)
GEMPY_BASEMENT_NAME = "basement"


def _normalize(value) -> str:
    return " ".join(str(value or "").strip().split())


def is_basement_bottom(value) -> bool:
    text = _normalize(value)
    return not text or text == BASEMENT_BOTTOM_LABEL or text in LEGACY_BASEMENT_BOTTOM_LABELS


def normalize_bottom_horizon(value) -> str:
    """Return the stored bottom horizon: empty for the basement labels."""
    return "" if is_basement_bottom(value) else _normalize(value)


def is_gempy_basement(name) -> bool:
    return _normalize(name).lower() == GEMPY_BASEMENT_NAME


def basement_unit_name(unit_rows) -> str:
    """Name of the unit that fills GemPy's basement, or "" when none is set.

    Units are listed young to old, so the last unit without a bottom horizon
    is the oldest one and wins if several are left without a base.
    """
    name = ""
    for row in unit_rows or []:
        unit_name = _normalize(row.get("name"))
        if unit_name and is_basement_bottom(row.get("bottom_horizon")):
            name = unit_name
    return name


def basement_display_name(name, unit_name) -> str:
    """Relabel GemPy's ``basement`` with ``unit_name``; other names pass through."""
    if unit_name and is_gempy_basement(name):
        return unit_name
    return name


def relabel_basement(name_map: dict, unit_name) -> dict:
    """Copy of an id -> name map with GemPy's ``basement`` renamed."""
    if not unit_name:
        return dict(name_map or {})
    return {key: basement_display_name(value, unit_name) for key, value in (name_map or {}).items()}
