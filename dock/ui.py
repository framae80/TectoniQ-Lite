from ..ui.tabs import (
    UiAuxTabsMixin,
    UiCalibrationTabMixin,
    UiDigitizeTabMixin,
    UiWorkspaceTabMixin,
)


class DockUiMixin(
    UiWorkspaceTabMixin,
    UiDigitizeTabMixin,
    UiCalibrationTabMixin,
    UiAuxTabsMixin,
):
    pass
