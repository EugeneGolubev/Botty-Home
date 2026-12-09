"""Custom ZHA quirk: SONOFF S60ZBTPF/S60ZBTPG + inching (auto on/off) buttons.

Same as zhaquirks.sonoff.s60zbtpf (zha-quirks 2.5.1) but the eWeLink cluster
0xFC11 also knows the manufacturer command 0x01 "protocol_data" that SONOFF
uses for inching (payload taken from zigbee-herdsman-converters sonoff.ts,
inchingControlSet). Adds two config buttons on every S60:
  * "Авто-включение через 30 с: вкл"  - after ANY off the plug turns itself
    back on after 30 s (runs inside the plug, no network needed);
  * "Авто-включение: выкл"            - disables inching.
The setting is stored in the plug, so a button is pressed once per plug.
"""

import zigpy.types as t
from zigpy.zcl.foundation import BaseCommandDefs, ZCLCommandDef

from zhaquirks.builder import QuirkBuilder
from zhaquirks.sonoff.s60zbtpf import (
    S60_POWER_FIX_FW_VERSION,
    SonoffEwelinkCluster,
    SonoffS60ElectricalMeasurement,
    SonoffS60OnOff,
)
from zigpy.zcl.clusters.smartenergy import Metering

COOLKIT = 0x1286  # SHENZHEN_COOLKIT_TECHNOLOGY_CO_LTD
INCHING_SECONDS = 30


def inching_payload(enable: bool, seconds: float, auto_on: bool = True) -> list[int]:
    """Build the SONOFF inching frame (see herdsman inchingControlSet)."""
    half_secs = int(round(seconds * 2))
    mode = 0x00
    if enable:
        mode |= 0x80
    # Tested on S60ZBTPF fw 0x2103 (2026-12-09): mode 0x80 = auto OFF after
    # every on; 0x81 = auto ON after every off (what we need for the router).
    if auto_on:
        mode |= 0x01
    data = [0x01, 0x17, 0x07, 0x80, mode, 0x00,
            half_secs & 0xFF, (half_secs >> 8) & 0xFF, 0x00, 0x00]
    check = 0
    for b in data:
        check ^= b
    return data + [check]


class SonoffEwelinkInchingCluster(SonoffEwelinkCluster):
    """eWeLink cluster with the protocol_data command."""

    class ServerCommandDefs(BaseCommandDefs):
        protocol_data = ZCLCommandDef(
            id=0x01,
            schema={"data": t.List[t.uint8_t]},
            manufacturer_code=COOLKIT,
        )


base = (
    QuirkBuilder("SONOFF", "S60ZBTPF")
    .applies_to("SONOFF", "S60ZBTPG")
    .replaces(SonoffEwelinkInchingCluster, endpoint_id=1)
    .switch(
        attribute_name=SonoffEwelinkCluster.AttributeDefs.network_led.name,
        cluster_id=SonoffEwelinkCluster.cluster_id,
        endpoint_id=1,
        translation_key="network_led",
        fallback_name="Network LED",
    )
    .prevent_default_entity_creation(
        endpoint_id=1, cluster_id=Metering.cluster_id, unique_id_suffix="1-1794"
    )
    .command_button(
        "protocol_data",
        SonoffEwelinkCluster.cluster_id,
        command_kwargs={"data": inching_payload(True, INCHING_SECONDS)},
        endpoint_id=1,
        unique_id_suffix="inching_auto_on_30s",
        translation_key="inching_auto_on_30s",
        fallback_name="Авто-включение через 30 с: вкл",
    )
    .command_button(
        "protocol_data",
        SonoffEwelinkCluster.cluster_id,
        command_kwargs={"data": inching_payload(False, INCHING_SECONDS)},
        endpoint_id=1,
        unique_id_suffix="inching_disable",
        translation_key="inching_disable",
        fallback_name="Авто-включение: выкл",
    )
)

(
    base.clone(omit_man_model_data=False)
    .firmware_version_filter(max_version=S60_POWER_FIX_FW_VERSION, allow_missing=True)
    .replaces(SonoffS60OnOff)
    .replaces(SonoffS60ElectricalMeasurement)
    .add_to_registry()
)
(
    base.clone(omit_man_model_data=False)
    .firmware_version_filter(min_version=S60_POWER_FIX_FW_VERSION, allow_missing=False)
    .add_to_registry()
)
