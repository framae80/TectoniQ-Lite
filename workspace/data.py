from .crs import TraceCrsMixin
from .geology import WorkspaceGeologyMixin
from .storage import WorkspaceMixin


class WorkspaceDataMixin(WorkspaceGeologyMixin, TraceCrsMixin, WorkspaceMixin):
    pass
