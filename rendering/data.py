from .display import RenderingMixin
from .state import ViewStateMixin


class RenderingDataMixin(ViewStateMixin, RenderingMixin):
    pass
