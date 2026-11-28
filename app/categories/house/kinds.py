"""House document categories (stored in Document.paper_kind) and groupings."""

from enum import Enum


class HouseKind(str, Enum):
    HOUSE_APPLIANCE = "house_appliance"
    OUTDOOR_GEAR = "outdoor_gear"
    WARRANTY_INVOICE = "warranty_invoice"
    MAINTENANCE_LOG = "maintenance_log"
    FLOOR_PLAN = "floor_plan"
    OWNERSHIP_DOCUMENT = "ownership_document"
    WARRANTY_TERMS = "warranty_terms"      # PLAN step 15: the maker's or shop's warranty conditions, found online
    RETURN_POLICY = "return_policy"        # PLAN step 15: the shop's return policy and how to return, found online


# Categories whose documents belong to one item (grouped by item_name).
ITEM_KINDS = frozenset({
    HouseKind.HOUSE_APPLIANCE.value, HouseKind.OUTDOOR_GEAR.value,
    HouseKind.WARRANTY_INVOICE.value, HouseKind.MAINTENANCE_LOG.value,
    HouseKind.WARRANTY_TERMS.value, HouseKind.RETURN_POLICY.value,
})
# Categories that say what KIND of item it is (drives the landing-page section).
ITEM_TYPE_KINDS = (HouseKind.HOUSE_APPLIANCE.value, HouseKind.OUTDOOR_GEAR.value)
# Non-item documents, shown in the Reference section.
REFERENCE_KINDS = (HouseKind.FLOOR_PLAN.value, HouseKind.OWNERSHIP_DOCUMENT.value)

ITEM_PAGE_TYPE = "house.item"
ROOM_PAGE_TYPE = "house.room"
