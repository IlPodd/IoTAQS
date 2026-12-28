"""Zones, as [center latitude, center longitude, half width in degrees, name].

This is the only definition: the device downloads it from /GetZones and the
map page draws it. The firmware holds at most 10 zones."""

geo_zones = [
    [39.228272, 9.109862, 0.00044, "Parchetto"],
    [39.229247, 9.109036, 0.00052, "Segreteria"],
    [39.230172, 9.108120, 0.00040, "Biblioteca"],
    [39.230572, 9.106862, 0.00056, "Sterrato"],
]

# Zone name sent by a device that is outside every zone
OUT_OF_ZONE = "out"

ZONE_NAMES = [name for _, _, _, name in geo_zones]

# Barrier -> its zone, the same as BARRIER_ID and ZONE in its sketch. Messages
# about any other zone or barrier are ignored.
barriers = {
    "Barrier_001": "Parchetto",
}
