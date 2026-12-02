"""Non-secret editor settings and the persisted offset contract."""
import json
import re

from ..config import APP_ROOT

INDEX_CONVENTION = "unicode_code_points_zero_based_end_exclusive"
LANGUAGES = {"l4": "L4", "scasp": "s(CASP)"}


def editor_settings():
    data = json.loads((APP_ROOT / "configuration" / "admin_editor.json").read_text())
    # These two values describe persisted data, rather than display preferences.
    if data["max_unit_slots"] != 5 or data["index_convention"] != INDEX_CONVENTION:
        raise ValueError("Changing unit slots or offset conventions requires a schema/data migration.")
    colors = data["unit_colors"]
    if len(colors) != 5 or any(not re.fullmatch(r"#[0-9a-fA-F]{6}", color) for color in colors):
        raise ValueError("Configure five hexadecimal unit colors.")
    if data["density"] not in {"compact", "comfortable"}:
        raise ValueError("Choose compact or comfortable admin density.")
    for key, low, high in (("page_size", 5, 100), ("preview_characters", 40, 500)):
        if type(data[key]) is not int or not low <= data[key] <= high:
            raise ValueError(f"Invalid admin setting: {key}.")
    return data
