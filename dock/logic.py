from ..objects import ObjectsTabMixin
from ..digitizing import DigitizingMixin, FaultStudioExportMixin, MapDigitizingMixin
from ..rendering import RenderingDataMixin
from ..sections import SectionsDataMixin
from ..workspace import WorkspaceDataMixin


class DockLogicMixin(
    ObjectsTabMixin,
    WorkspaceDataMixin,
    SectionsDataMixin,
    RenderingDataMixin,
    MapDigitizingMixin,
    FaultStudioExportMixin,
    DigitizingMixin,
):
    """Aggregate Lite domain mixins.

    The implementation will be filled progressively during the refactor.
    """

    pass
