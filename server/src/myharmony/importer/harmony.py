"""Convert a Harmony Hub configuration export into a myharmony Config.

The export has command names but no IR codes; codes are learned later.
"""

from __future__ import annotations

import re

from pydantic import BaseModel

from myharmony.config.model import Activity, Config, Device, DeviceTarget, PowerSpec

NAV_ROLES = ("ControlsAppleTVActivityRole", "PlayMovieActivityRole",
             "PlayGameActivityRole", "SmartTVActivityRole")
IGNORED_ROLES = ("DisplayActivityRole", "KeyboardTextEntryActivityRole")


class ImportReport(BaseModel):
    config: Config
    warnings: list[str]


def slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")


def _first_action(actions) -> str | None:
    if isinstance(actions, list) and actions:
        return actions[0].get("IRCommandName")
    return None


def import_harmony(hub_config: dict, *, renames: dict[str, str] | None = None,
                   driver: str = "esp_ir") -> ImportReport:
    renames = renames or {}
    data = hub_config.get("data", hub_config)
    warnings: list[str] = []

    def label(x: str) -> str:
        return renames.get(x, x)

    hub_ids: dict[str, str] = {}
    devices: dict[str, Device] = {}
    relative = {dev for act in data.get("activity", [])
                for dev, f in (act.get("fixit") or {}).items() if f.get("isRelativePower")}

    for d in data.get("device", []):
        name = label(d["label"])
        dev_id = slug(name)
        hub_ids[d["id"]] = dev_id
        names = [f["name"] for g in d.get("controlGroup", []) for f in g.get("function", [])]
        pf = d.get("powerFeatures") or {}
        on = _first_action(pf.get("PowerOnActions"))
        off = _first_action(pf.get("PowerOffActions"))
        for cmd in (on, off):  # Harmony keeps some power commands outside the command list
            if cmd and cmd not in names:
                names.append(cmd)
        toggle = None
        if on and on == off:  # the same command for on and off is a toggle
            toggle, on, off = on, None, None
        if on == "PowerToggle":
            on = None  # a toggle named as "power on" is a toggle, not a discrete on
        if off == "PowerToggle":
            off = None
        if toggle is None and "PowerToggle" in names and not (on and off):
            toggle = "PowerToggle"
        devices[dev_id] = Device(
            name=name, drivers=[driver],
            power=PowerSpec(on=on, off=off, toggle=toggle, always_on=d["id"] in relative),
            commands={n: {driver: {}} for n in names},
        )

    activities: dict[str, Activity] = {}
    for a in data.get("activity", []):
        if a.get("id") == "-1":
            continue
        name = label(a["label"])
        act_id = slug(name)
        targets: dict[str, DeviceTarget] = {}
        for hub_dev, f in (a.get("fixit") or {}).items():
            dev_id = hub_ids.get(hub_dev)
            if dev_id is None or f.get("Power") != "On":
                continue
            inp = f.get("Input")
            key = None
            if inp:
                key = inp.replace(" ", "")
                wanted = "input" + inp.lower().replace(" ", "")
                dev = devices[dev_id]
                cmd = next((c for c in dev.commands if c.lower() == wanted), None)
                if cmd is None:
                    warnings.append(f"activity '{act_id}': device '{dev_id}' has no command "
                                    f"for input '{inp}'; input left out")
                    key = None
                else:
                    dev.inputs[key] = cmd
            targets[dev_id] = DeviceTarget(power="on", input=key)

        roles: dict[str, str] = {}
        hub_roles = a.get("roles") or {}
        if "VolumeActivityRole" in hub_roles:
            roles["volume"] = hub_ids[hub_roles["VolumeActivityRole"]]
        if "ChannelChangingActivityRole" in hub_roles:
            roles["channel"] = hub_ids[hub_roles["ChannelChangingActivityRole"]]
        nav = next((hub_roles[r] for r in NAV_ROLES if r in hub_roles), None)
        if nav is not None:
            roles["navigation"] = roles["transport"] = hub_ids[nav]
        for r in hub_roles:
            if r in IGNORED_ROLES:
                warnings.append(f"activity '{act_id}': role {r} ignored")
        activities[act_id] = Activity(name=name, devices=targets, roles=roles)

    config = Config(devices=devices, activities=activities, global_buttons={"Off": "off"})
    return ImportReport(config=config, warnings=warnings)
