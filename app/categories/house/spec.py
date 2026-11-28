"""House's CategorySpec."""

from app.categories.base import (
    DEFAULT_MEDIA, KindSpec, dated_by_fields, CategorySpec, EntityTypeSpec, FactPolicy, FactSpec, FieldKind, FieldSpec, FiledAs,
    LinkSpec, MediaKind, NavLink, SourceKind, WikiSchema,
)
from app.categories.house.kinds import ITEM_KINDS, ITEM_TYPE_KINDS, ITEM_PAGE_TYPE, ROOM_PAGE_TYPE, HouseKind
from app.categories.house.handler import HouseHandler, read_warranty
from app.categories.house.overview import house_overview_card
from app.categories.house.warranty import house_derived_fields
from app.models.category import Category
from app.privacy.tiers import Tier

_WARRANTY = frozenset({HouseKind.WARRANTY_INVOICE.value})
_MAINTENANCE = frozenset({HouseKind.MAINTENANCE_LOG.value})
_FLOOR_PLAN = frozenset({HouseKind.FLOOR_PLAN.value})
_RETURN = frozenset({HouseKind.RETURN_POLICY.value})
_FOUND_ONLINE = frozenset({HouseKind.HOUSE_APPLIANCE.value, HouseKind.OUTDOOR_GEAR.value,
                           HouseKind.WARRANTY_TERMS.value, HouseKind.RETURN_POLICY.value})

def _room_options(session):
    from app.services.household import room_options     # lazy: the household service imports the subjects service
    return room_options(session)


SPEC = CategorySpec(
    category=Category.HOUSE,
    label="House",
    keeps_items=True,
    from_guess={"item_name": "item", "room": "room", "purchase_date": "paper_date"},
    description=(
        "The home itself: appliance and outdoor-gear manuals, warranties and purchase invoices, "
        "maintenance records, floor plans and pipe/electrical layouts, and property ownership documents."
    ),
    home_url="/house",
    kinds=(
        KindSpec(HouseKind.HOUSE_APPLIANCE.value, "House appliance",
                     "Manual or documentation for an indoor appliance (boiler, dishwasher, oven, heat pump...).", suggested_tier=Tier.LOW, files_as=frozenset({FiledAs.WIKI})),
        KindSpec(HouseKind.OUTDOOR_GEAR.value, "Outdoor gear",
                     "Manual or documentation for outdoor equipment (lawnmower, barbecue, garden tools...).", suggested_tier=Tier.LOW, files_as=frozenset({FiledAs.WIKI})),
        KindSpec(HouseKind.WARRANTY_INVOICE.value, "Warranty / invoice",
                     "A purchase invoice, receipt, online order confirmation or warranty certificate for a household item.", suggested_tier=Tier.LOW, reader=read_warranty, files_as=frozenset({FiledAs.WIKI, FiledAs.TODOS}),
                     dated_by=dated_by_fields("purchase_date")),
        KindSpec(HouseKind.WARRANTY_TERMS.value, "Warranty terms",
                     "The maker's or shop's warranty conditions for a household item: what is covered, for how long, "
                     "how to claim. Found online by the Hub for a purchase, or sent in.", suggested_tier=Tier.LOW,
                     files_as=frozenset({FiledAs.WIKI})),
        KindSpec(HouseKind.RETURN_POLICY.value, "Return policy",
                     "A shop's return policy, or its instructions for returning an order. Found online by the Hub for "
                     "a purchase, or sent in.", suggested_tier=Tier.LOW, files_as=frozenset({FiledAs.WIKI})),
        KindSpec(HouseKind.MAINTENANCE_LOG.value, "Maintenance log",
                     "A service, repair or inspection done on a household item — typed in by hand, "
                     "optionally with its receipt or report attached.", kind=SourceKind.RECORD, suggested_tier=Tier.LOW, files_as=frozenset({FiledAs.WIKI}),
                     dated_by=dated_by_fields("service_date")),
        KindSpec(HouseKind.FLOOR_PLAN.value, "Floor plan",
                     "A floor plan, or a diagram, photo or video of the house's pipes, sewage, wiring or floors.",
                     accepted_media=DEFAULT_MEDIA | {MediaKind.VIDEO}, suggested_tier=Tier.LOW, files_as=frozenset({FiledAs.WIKI})),
        KindSpec(HouseKind.OWNERSHIP_DOCUMENT.value, "Ownership document",
                     "A property deed, land registry record or purchase contract for the house.", suggested_tier=Tier.MID, files_as=frozenset({FiledAs.WIKI})),
    ),
    fields=(
        FieldSpec("item_name", "Item", FieldKind.SUGGEST, kinds=ITEM_KINDS, required=True,
                  help="The same name groups the item's manual, warranty and maintenance records."),
        FieldSpec("room", "Room / location", FieldKind.SUGGEST, kinds=ITEM_KINDS, choices_provider=_room_options,
                  help="Pick a room of the house; a new name adds it to the list."),
        FieldSpec("warranty_expiry", "Warranty expires", FieldKind.DATE, kinds=_WARRANTY,
                  help="Leave blank to have it read from the document (or assumed from the purchase date)."),
        FieldSpec("purchase_date", "Purchase / invoice date", FieldKind.DATE, kinds=_WARRANTY,
                  help="Used to assume Portugal's 3-year legal guarantee when no expiry date is stated."),
        FieldSpec("service_date", "Service date", FieldKind.DATE, kinds=_MAINTENANCE, required=True),
        FieldSpec("return_until", "Can be returned until", FieldKind.DATE, kinds=_RETURN,
                  help="The last day of the return period; after it the Hub takes this paper out of use."),
        FieldSpec("source_url", "Found at", FieldKind.TEXT, kinds=_FOUND_ONLINE,
                  help="The web page the Hub took this paper from."),
        FieldSpec("notes", "Notes", FieldKind.LONGTEXT, kinds=_MAINTENANCE),
        FieldSpec("system_type", "System", FieldKind.SUGGEST, kinds=_FLOOR_PLAN, required=True,
                  help="e.g. Pipes, Sewage, Electricity, Floor material."),
        FieldSpec("indoor_outdoor", "Indoor / outdoor", FieldKind.CHOICE, kinds=_FLOOR_PLAN, required=True,
                  choices=(("indoor", "Indoor"), ("outdoor", "Outdoor"))),
        FieldSpec("observations", "Observations", FieldKind.LONGTEXT, kinds=_FLOOR_PLAN,
                  media=frozenset({MediaKind.IMAGE, MediaKind.VIDEO}),
                  help="For photos and videos: what the picture shows."),
    ),
    handler=HouseHandler(),
    nav_links=(NavLink("Items & documents", "/house"),),
    overview_card=house_overview_card,
    document_url=lambda document: f"/house/documents/{document.id}",
    wiki=WikiSchema(
        entity_types=(
            EntityTypeSpec(
                page_type=ITEM_PAGE_TYPE, label="Items", key_field="item_name", kinds=ITEM_KINDS, subject_kind="thing",
                links=(LinkSpec("room", ROOM_PAGE_TYPE),),
                facts=(
                    FactSpec("type", "Type", "category", kinds=frozenset(ITEM_TYPE_KINDS)),
                    FactSpec("room", "Room / location", "room"),
                    FactSpec("warranty_expires", "Warranty expires", "effective_warranty_expiry",
                             kinds=_WARRANTY, policy=FactPolicy.LATEST, note_field="warranty_expiry_note"),
                    FactSpec("last_serviced", "Last serviced", "service_date",
                             kinds=_MAINTENANCE, policy=FactPolicy.LATEST),
                ),
            ),
            EntityTypeSpec(
                page_type=ROOM_PAGE_TYPE, label="Rooms", key_field="room",
                kinds=ITEM_KINDS, facts=(),
            ),
        ),
    ),
    record_url=lambda record: f"/house/records/{record.id}",
    derive_fields=house_derived_fields,
)
