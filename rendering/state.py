class ViewStateMixin:
    def capture_workspace_view_state(self):
        return {}

    def restore_workspace_view_state(self, view_state):
        if not isinstance(view_state, dict) or not view_state:
            if self.combo_calib_sec.count() > 0:
                self.set_active_section(self.combo_calib_sec.currentText())
            return
        active_section = view_state.get("active_section")
        if active_section:
            self.set_active_section(active_section)
