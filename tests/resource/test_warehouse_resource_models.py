"""
Property-based tests for Warehouse, ResourceItem, and ResourceRequest model changes.

Validates: Requirements 6.1–6.3, 7.1–7.3, 8.1–8.4

Properties tested:
  Property 2 (Warehouse):     WarehouseBase.model_dump() must not contain `capacity_status`
  Property 2 (ResourceItem):  ResourceItemBase.model_dump() must not contain `warehouse_location`
  Property 2 (ResourceRequest): ResourceRequestBase.model_dump() must not contain
                                 `requestor_name`, `resource_category`, `resource_item_id`,
                                 `item_requested`
  Property 1 (ResourceRequest): ResourceRequestBase without `display_id` raises ValidationError
  Property 4 (ResourceRequest): ResourceRequestBase.model_dump(exclude_none=True) contains
                                 all required DB column keys
"""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app.models.resource import ResourceItemBase, ResourceItemUpdate, ResourceRequestBase
from app.models.warehouse import WarehouseBase, WarehouseUpdate

# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Hypothesis strategies for required primitive fields
nonempty_text = st.text(min_size=1, max_size=100).filter(lambda s: s.strip() != "")
severity_st = st.sampled_from(["Critical", "High", "Medium", "Low"])
positive_int = st.integers(min_value=1, max_value=10_000)
nonneg_int = st.integers(min_value=0, max_value=10_000)
lat_st = st.floats(min_value=-90.0, max_value=90.0, allow_nan=False, allow_infinity=False)
lng_st = st.floats(min_value=-180.0, max_value=180.0, allow_nan=False, allow_infinity=False)
optional_text = st.one_of(st.none(), nonempty_text)
stock_status_st = st.sampled_from(["Sufficient", "Low Stock", "Critical"])


@st.composite
def warehouse_base_kwargs(draw: st.DrawFn) -> dict:
    """Generate valid keyword-arguments for WarehouseBase."""
    return {
        "name": draw(nonempty_text),
        "state": draw(nonempty_text),
        "district": draw(nonempty_text),
        "postcode": draw(optional_text),
        "full_address": draw(nonempty_text),
        "lat": draw(lat_st),
        "lng": draw(lng_st),
        "contact_number": draw(nonempty_text),
    }


@st.composite
def resource_item_base_kwargs(draw: st.DrawFn) -> dict:
    """Generate valid keyword-arguments for ResourceItemBase."""
    return {
        "name": draw(nonempty_text),
        "category": draw(nonempty_text),
        "unit": draw(nonempty_text),
        "stock_level": draw(nonneg_int),
        "min_threshold": draw(nonneg_int),
        "warehouse_id": draw(optional_text),
        "resource_type_id": draw(optional_text),
        "status": draw(st.one_of(st.none(), stock_status_st)),
        "display_id": draw(nonempty_text),
    }


@st.composite
def resource_request_base_kwargs(draw: st.DrawFn) -> dict:
    """Generate valid keyword-arguments for ResourceRequestBase (with display_id)."""
    return {
        "requested_by_user_id": draw(optional_text),
        "incident_id": draw(optional_text),
        "agency": draw(nonempty_text),
        "district": draw(nonempty_text),
        "resource_type_id": draw(optional_text),
        "warehouse_id": draw(optional_text),
        "quantity_requested": draw(positive_int),
        "unit": draw(st.one_of(st.none(), nonempty_text)),
        "urgency": draw(severity_st),
        "justification": draw(nonempty_text),
        "display_id": draw(nonempty_text),
        "approved_by_user_id": draw(optional_text),
        "rejection_reason": draw(optional_text),
    }


# ---------------------------------------------------------------------------
# WarehouseBase — Property 2
# Validates: Requirements 6.1, 6.2, 6.3
# ---------------------------------------------------------------------------

class TestWarehouseBaseVirtualFieldRemoval:
    """
    Property 2: WarehouseBase.model_dump() must not contain `capacity_status`.

    Validates: Requirements 6.1–6.3
    """

    @given(kwargs=warehouse_base_kwargs())
    @settings(max_examples=50)
    def test_capacity_status_absent_from_model_dump(self, kwargs: dict) -> None:
        """
        Property 2 (Warehouse): `capacity_status` must never appear in WarehouseBase.model_dump().

        Validates: Requirement 6.1
        """
        model = WarehouseBase(**kwargs)
        dumped = model.model_dump()
        assert "capacity_status" not in dumped, (
            f"`capacity_status` found in WarehouseBase.model_dump() — "
            f"it must have been removed as it is not a DB column. Keys: {list(dumped.keys())}"
        )

    @given(kwargs=warehouse_base_kwargs())
    @settings(max_examples=50)
    def test_capacity_status_absent_from_warehouse_update_dump(self, kwargs: dict) -> None:
        """
        Property 2 (WarehouseUpdate): `capacity_status` must never appear in WarehouseUpdate.model_dump().

        Validates: Requirement 6.2
        """
        # WarehouseUpdate accepts all-optional fields; pass a subset of warehouse kwargs
        update_kwargs = {
            k: v for k, v in kwargs.items()
            if k in {"name", "state", "district", "postcode", "full_address",
                     "lat", "lng", "contact_number"}
        }
        model = WarehouseUpdate(**update_kwargs)
        dumped = model.model_dump()
        assert "capacity_status" not in dumped, (
            f"`capacity_status` found in WarehouseUpdate.model_dump() — "
            f"it must not be present. Keys: {list(dumped.keys())}"
        )

    @given(kwargs=warehouse_base_kwargs())
    @settings(max_examples=50)
    def test_required_db_columns_present_in_warehouse_base(self, kwargs: dict) -> None:
        """
        Property 4 (Warehouse): WarehouseBase.model_dump(exclude_none=True) contains all required
        DB column keys for the `warehouses` table.

        Validates: Requirement 6.3
        """
        model = WarehouseBase(**kwargs)
        dumped = model.model_dump(exclude_none=True)
        required_keys = {"name", "state", "district", "full_address", "lat", "lng", "contact_number"}
        missing = required_keys - dumped.keys()
        assert not missing, (
            f"WarehouseBase is missing required DB column keys: {missing}"
        )


# ---------------------------------------------------------------------------
# ResourceItemBase — Property 2
# Validates: Requirements 7.1, 7.2, 7.3
# ---------------------------------------------------------------------------

class TestResourceItemBaseVirtualFieldRemoval:
    """
    Property 2: ResourceItemBase.model_dump() must not contain `warehouse_location`.

    Validates: Requirements 7.1–7.3
    """

    @given(kwargs=resource_item_base_kwargs())
    @settings(max_examples=50)
    def test_warehouse_location_absent_from_model_dump(self, kwargs: dict) -> None:
        """
        Property 2 (ResourceItem): `warehouse_location` must never appear in
        ResourceItemBase.model_dump().

        Validates: Requirement 7.1
        """
        model = ResourceItemBase(**kwargs)
        dumped = model.model_dump()
        assert "warehouse_location" not in dumped, (
            f"`warehouse_location` found in ResourceItemBase.model_dump() — "
            f"it must have been removed as it is not a DB column. Keys: {list(dumped.keys())}"
        )

    @given(kwargs=resource_item_base_kwargs())
    @settings(max_examples=50)
    def test_warehouse_location_absent_from_update_dump(self, kwargs: dict) -> None:
        """
        Property 2 (ResourceItemUpdate): `warehouse_location` must never appear in
        ResourceItemUpdate.model_dump().

        Validates: Requirement 7.2
        """
        update_kwargs = {
            k: v for k, v in kwargs.items()
            if k in {"name", "category", "unit", "stock_level", "min_threshold",
                     "warehouse_id", "status", "display_id"}
        }
        model = ResourceItemUpdate(**update_kwargs)
        dumped = model.model_dump()
        assert "warehouse_location" not in dumped, (
            f"`warehouse_location` found in ResourceItemUpdate.model_dump() — "
            f"it must not be present. Keys: {list(dumped.keys())}"
        )

    @given(kwargs=resource_item_base_kwargs())
    @settings(max_examples=50)
    def test_display_id_required_in_resource_item_base(self, kwargs: dict) -> None:
        """
        Property 1 (ResourceItem): ResourceItemBase without `display_id` raises ValidationError.

        Validates: Requirement 2.1
        """
        kwargs_no_id = {k: v for k, v in kwargs.items() if k != "display_id"}
        with pytest.raises(ValidationError):
            ResourceItemBase(**kwargs_no_id)

    @given(kwargs=resource_item_base_kwargs())
    @settings(max_examples=50)
    def test_required_db_columns_present_in_resource_item_base(self, kwargs: dict) -> None:
        """
        Property 4 (ResourceItem): ResourceItemBase.model_dump(exclude_none=True) contains
        all required DB column keys for `warehouse_inventory` joined with `resource_types`.

        Validates: Requirement 7.3
        """
        model = ResourceItemBase(**kwargs)
        dumped = model.model_dump(exclude_none=True)
        # Required DB column fields (always present because they have non-None defaults or are required)
        required_keys = {"name", "category", "unit", "stock_level", "min_threshold", "display_id"}
        missing = required_keys - dumped.keys()
        assert not missing, (
            f"ResourceItemBase is missing required DB column keys: {missing}"
        )


# ---------------------------------------------------------------------------
# ResourceRequestBase — Properties 1, 2, 4
# Validates: Requirements 8.1, 8.2, 8.3, 8.4
# ---------------------------------------------------------------------------

RESOURCE_REQUEST_REMOVED_FIELDS = {
    "requestor_name",
    "resource_category",
    "resource_item_id",
    "item_requested",
}

RESOURCE_REQUEST_REQUIRED_DB_COLUMNS = {
    "agency",
    "district",
    "quantity_requested",
    "urgency",
    "justification",
    "display_id",
}


class TestResourceRequestBaseModelChanges:
    """
    Tests for ResourceRequestBase virtual field removal, display_id enforcement,
    and required DB column retention.

    Validates: Requirements 8.1–8.4
    """

    @given(kwargs=resource_request_base_kwargs())
    @settings(max_examples=50)
    def test_virtual_fields_absent_from_model_dump(self, kwargs: dict) -> None:
        """
        Property 2 (ResourceRequest): model_dump() must not contain removed virtual fields.

        Validates: Requirement 8.1
        """
        model = ResourceRequestBase(**kwargs)
        dumped = model.model_dump()
        present_virtual = RESOURCE_REQUEST_REMOVED_FIELDS & dumped.keys()
        assert not present_virtual, (
            f"Removed virtual fields still present in ResourceRequestBase.model_dump(): "
            f"{present_virtual}. These fields have no DB column in `resource_requests`."
        )

    @given(kwargs=resource_request_base_kwargs())
    @settings(max_examples=50)
    def test_display_id_required(self, kwargs: dict) -> None:
        """
        Property 1 (ResourceRequest): ResourceRequestBase without `display_id` raises ValidationError.

        Validates: Requirement 2.1, 8.2
        """
        kwargs_no_id = {k: v for k, v in kwargs.items() if k != "display_id"}
        with pytest.raises(ValidationError):
            ResourceRequestBase(**kwargs_no_id)

    @given(kwargs=resource_request_base_kwargs())
    @settings(max_examples=50)
    def test_required_db_columns_present(self, kwargs: dict) -> None:
        """
        Property 4 (ResourceRequest): ResourceRequestBase.model_dump(exclude_none=True)
        contains all required DB column keys for `resource_requests`.

        Validates: Requirement 8.3
        """
        model = ResourceRequestBase(**kwargs)
        dumped = model.model_dump(exclude_none=True)
        missing = RESOURCE_REQUEST_REQUIRED_DB_COLUMNS - dumped.keys()
        assert not missing, (
            f"ResourceRequestBase is missing required DB column keys: {missing}"
        )

    def test_display_id_required_unit(self) -> None:
        """
        Unit: constructing ResourceRequestBase without `display_id` raises ValidationError
        on a concrete example.

        Validates: Requirement 8.2
        """
        with pytest.raises(ValidationError):
            ResourceRequestBase(
                agency="NADMA",
                district="Kuala Lumpur",
                quantity_requested=10,
                urgency="High",
                justification="Flood relief supplies needed",
                # display_id intentionally omitted
            )

    def test_valid_resource_request_base_unit(self) -> None:
        """
        Unit: ResourceRequestBase with a valid display_id constructs successfully.

        Validates: Requirement 8.2
        """
        model = ResourceRequestBase(
            agency="NADMA",
            district="Kuala Lumpur",
            quantity_requested=10,
            urgency="High",
            justification="Flood relief supplies needed",
            display_id="REQ-2026-001",
        )
        assert model.display_id == "REQ-2026-001"
        dumped = model.model_dump()
        # Removed virtual fields must be absent
        for field in RESOURCE_REQUEST_REMOVED_FIELDS:
            assert field not in dumped, f"Removed field `{field}` still present in model_dump()"
        # Required columns must be present
        for col in RESOURCE_REQUEST_REQUIRED_DB_COLUMNS:
            assert col in dumped, f"Required DB column `{col}` missing from model_dump()"

    def test_warehouse_base_no_capacity_status_unit(self) -> None:
        """
        Unit: WarehouseBase does not have `capacity_status` in model fields.

        Validates: Requirement 6.1
        """
        model = WarehouseBase(
            name="Warehouse Kuala Lumpur",
            state="Selangor",
            district="Petaling Jaya",
            full_address="123 Jalan Main, PJ",
            lat=3.1234,
            lng=101.5678,
            contact_number="+60123456789",
        )
        dumped = model.model_dump()
        assert "capacity_status" not in dumped

    def test_resource_item_base_no_warehouse_location_unit(self) -> None:
        """
        Unit: ResourceItemBase does not have `warehouse_location` in model fields.

        Validates: Requirement 7.1
        """
        model = ResourceItemBase(
            name="Water Bottle",
            category="Consumables",
            unit="litre",
            stock_level=500,
            min_threshold=100,
            display_id="RES-001",
        )
        dumped = model.model_dump()
        assert "warehouse_location" not in dumped
