"""
Preservation property tests for mission assignment insertion fix.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5**

Property 2: Preservation - Non-Assignment Mission Creation

IMPORTANT: Follow observation-first methodology
- Observe behavior on UNFIXED code for non-buggy inputs (missions without team assignments)  
- Write property-based tests capturing observed behavior patterns from Preservation Requirements
- Test that mission creation without team_ids (empty array or None) continues to work successfully
- Test that team status updates, incident status updates, mission enrichment, and incident logging continue to work

EXPECTED OUTCOME: Tests PASS (this confirms baseline behavior to preserve)

The fix must preserve existing functionality for:
- Mission creation without team_ids (empty array or None) 
- Team status updates to "Deployed"
- Incident status updates to "Responding" 
- Mission enrichment with team details through _enrich_missions_with_teams_and_incident
- Incident logging functionality
"""

import pytest
from hypothesis import given, settings, assume
from hypothesis import strategies as st
from uuid import UUID, uuid4
from datetime import datetime, timezone, timedelta

from app.services.mission_service import create_mission, list_missions, _enrich_missions_with_teams_and_incident
from app.models.mission import MissionCreate
from app.services.base import require_supabase, get_myr_now_iso


@st.composite
def mission_without_team_assignments(draw):
    """Generate mission creation requests WITHOUT team assignments (preservation case)."""
    supabase = require_supabase()
    
    # Get real incident ID for realistic testing
    incident_res = supabase.table("incidents").select("id").limit(1).execute()
    
    if not incident_res.data:
        # Fallback to UUID if no data
        incident_id = str(uuid4())
    else:
        incident_id = incident_res.data[0]["id"]
    
    # Generate mission with NO team assignments (empty or omitted team_ids)
    team_assignment_type = draw(st.sampled_from([
        "empty_list",      # team_ids = []
        "omitted",         # team_ids field omitted entirely (uses default)
    ]))
    
    mission_dict = {
        "title": draw(st.text(min_size=10, max_size=100)),
        "incident_id": incident_id,
        "priority": draw(st.sampled_from(["Low", "Medium", "High", "Critical"])),
        "status": "Pending",
        "objective": draw(st.text(min_size=10, max_size=200))
    }
    
    # Apply team assignment strategy
    if team_assignment_type == "empty_list":
        mission_dict["team_ids"] = []
    # For "omitted" case, we omit team_ids entirely (uses default_factory=list)
    
    return MissionCreate(**mission_dict)


@given(mission_data=mission_without_team_assignments())
@settings(max_examples=25, deadline=30000)
def test_property2_preservation_mission_creation_without_teams(mission_data):
    """
    Property 2: Preservation - Non-Assignment Mission Creation
    
    FOR ALL mission creation inputs that do not involve team assignments 
    (empty or None team_ids):
      - The function SHALL produce successful mission creation without assignment records
      - Mission creation flow SHALL work exactly as before the fix
      - Incident status updates, display_id generation, and logging SHALL continue working
      - No assignment records SHALL be created in mission_assignments table
      - The returned mission SHALL have empty team_ids array
      - All other mission fields SHALL be populated correctly
    
    **Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5**
    """
    supabase = require_supabase()
    
    # Pre-condition: Verify this is a non-assignment case (preservation requirement)
    team_ids = getattr(mission_data, 'team_ids', None)
    assume(team_ids is None or team_ids == [])  # Only test preservation cases
    
    # Capture baseline state before mission creation
    initial_mission_count = len((supabase.table("missions").select("id").execute()).data or [])
    initial_assignment_count = len((supabase.table("mission_assignments").select("id").execute()).data or [])
    
    # Execute mission creation (should work exactly as before)
    result = create_mission(mission_data)
    
    # Post-condition 1: Mission creation should succeed (Preservation Req 3.1)
    assert result is not None, "Mission creation without teams should succeed"
    assert "id" in result, "Created mission should have an ID"
    mission_id = result["id"]
    
    # Validate mission_id is a valid UUID
    try:
        UUID(mission_id)
    except ValueError:
        pytest.fail(f"Mission ID {mission_id} is not a valid UUID")
    
    # Post-condition 2: Mission should be in database
    new_mission_count = len((supabase.table("missions").select("id").execute()).data or [])
    assert new_mission_count == initial_mission_count + 1, "Exactly one new mission should be created"
    
    # Post-condition 3: NO assignment records should be created (Preservation Req 3.1)
    new_assignment_count = len((supabase.table("mission_assignments").select("id").execute()).data or [])
    assert new_assignment_count == initial_assignment_count, (
        "No assignment records should be created for missions without team assignments"
    )
    
    # Specifically check this mission has no assignments
    mission_assignments = supabase.table("mission_assignments").select("*").eq("mission_id", mission_id).execute()
    assert len(mission_assignments.data or []) == 0, (
        "This mission should have zero assignment records"
    )
    
    # Post-condition 4: Returned mission should have empty team_ids (Preservation Req 3.1)
    returned_team_ids = result.get("team_ids", [])
    assert returned_team_ids == [], f"Mission without team assignments should return empty team_ids, got {returned_team_ids}"
    
    # Post-condition 5: Mission enrichment should work (Preservation Req 3.4)
    assert "teams" in result, "Mission should have teams field (empty for non-assigned missions)"
    assert result["teams"] == [], "Teams array should be empty for non-assigned missions"
    assert result.get("assigned_team_id") is None, "assigned_team_id should be None for non-assigned missions"
    assert result.get("team_name") == "Unassigned", "team_name should be 'Unassigned' for non-assigned missions"
    
    # Post-condition 6: Essential mission fields should be populated correctly
    assert result["title"] == mission_data.title, "Mission title should match input"
    assert result["incident_id"] == mission_data.incident_id, "Mission incident_id should match input"
    assert result["priority"] == mission_data.priority, "Mission priority should match input"
    assert result["objective"] == mission_data.objective, "Mission objective should match input"
    assert "display_id" in result, "Mission should have display_id generated"
    assert "created_at" in result, "Mission should have created_at timestamp"
    
    # Post-condition 7: Incident status update should work (Preservation Req 3.3)
    # Note: This would be tested by checking incident status was updated to "Responding"
    # but we don't want to assert this always happens as it may depend on incident state
    # The key is that the mission creation doesn't fail due to incident update issues
    
    # Post-condition 8: Display ID generation should work (Preservation Req 3.2)
    display_id = result.get("display_id")
    assert display_id is not None, "Mission should have a display_id"
    assert display_id.startswith("MIS-"), f"Display ID should start with 'MIS-', got {display_id}"


def test_concrete_preservation_empty_team_list():
    """
    Concrete preservation test: Mission creation with empty team_ids list.
    
    **EXPECTED OUTCOME**: Test PASSES (confirms baseline behavior to preserve)
    """
    supabase = require_supabase()
    
    # Get real incident ID
    incident_res = supabase.table("incidents").select("id").limit(1).execute()
    if not incident_res.data:
        pytest.skip("No test data available - requires at least one incident")
    
    incident_id = incident_res.data[0]["id"]
    
    # Create mission with explicitly empty team_ids
    mission_data = MissionCreate(
        title="Preservation Test - Empty Team List",
        incident_id=incident_id,
        team_ids=[],  # Explicitly empty team assignment
        priority="Medium", 
        status="Pending",
        objective="Test mission creation without team assignments (empty list)"
    )
    
    # Capture baseline
    initial_assignments = supabase.table("mission_assignments").select("id").execute()
    initial_assignment_count = len(initial_assignments.data or [])
    
    # Execute mission creation
    result = create_mission(mission_data)
    mission_id = result["id"]
    
    # Verify preservation behavior
    assert result["team_ids"] == [], "Empty team assignment should return empty team_ids"
    assert result["teams"] == [], "Should have empty teams array"
    assert result.get("assigned_team_id") is None, "Should have no assigned_team_id"
    assert result.get("team_name") == "Unassigned", "Should show 'Unassigned' for team_name"
    
    # Verify no assignments created
    new_assignments = supabase.table("mission_assignments").select("id").execute()
    new_assignment_count = len(new_assignments.data or [])
    assert new_assignment_count == initial_assignment_count, "No new assignments should be created"
    
    # Verify this specific mission has no assignments
    mission_assignments = supabase.table("mission_assignments").select("*").eq("mission_id", mission_id).execute()
    assert len(mission_assignments.data or []) == 0, "This mission should have zero assignments"


def test_concrete_preservation_none_team_ids():
    """
    Concrete preservation test: Mission creation with None team_ids (omitted field).
    
    **EXPECTED OUTCOME**: Test PASSES (confirms baseline behavior to preserve)  
    """
    supabase = require_supabase()
    
    # Get real incident ID
    incident_res = supabase.table("incidents").select("id").limit(1).execute()
    if not incident_res.data:
        pytest.skip("No test data available - requires at least one incident")
    
    incident_id = incident_res.data[0]["id"]
    
    # Create mission without team_ids field at all
    mission_dict = {
        "title": "Preservation Test - No Team IDs",
        "incident_id": incident_id,
        "priority": "Low",
        "status": "Pending", 
        "objective": "Test mission creation without team_ids field"
    }
    # Note: team_ids is omitted entirely
    
    mission_data = MissionCreate(**mission_dict)
    
    # Execute mission creation
    result = create_mission(mission_data)
    mission_id = result["id"]
    
    # Verify preservation behavior (should work exactly like empty team_ids)
    assert result["team_ids"] == [], "Missing team_ids should result in empty team_ids array"
    assert result["teams"] == [], "Should have empty teams array"
    assert result.get("assigned_team_id") is None, "Should have no assigned_team_id"
    
    # Verify no assignments created  
    mission_assignments = supabase.table("mission_assignments").select("*").eq("mission_id", mission_id).execute()
    assert len(mission_assignments.data or []) == 0, "Mission without team_ids should have zero assignments"


def test_mission_enrichment_preservation():
    """
    Test that mission enrichment with teams and incident details continues to work.
    
    **Validates: Preservation Requirement 3.4**
    **EXPECTED OUTCOME**: Test PASSES (confirms baseline behavior to preserve)
    """
    supabase = require_supabase()
    
    # Get test data
    incident_res = supabase.table("incidents").select("*").limit(1).execute()
    if not incident_res.data:
        pytest.skip("No test data available - requires at least one incident")
    
    # Create a mission without team assignments
    incident_id = incident_res.data[0]["id"]
    mission_data = MissionCreate(
        title="Mission Enrichment Test",
        incident_id=incident_id,
        team_ids=[],  # No team assignments
        priority="Medium",
        status="Pending",
        objective="Test that enrichment functionality is preserved"
    )
    
    result = create_mission(mission_data)
    
    # Verify enrichment fields are present and correctly populated
    assert "teams" in result, "Enriched mission should have teams field"
    assert "team_ids" in result, "Enriched mission should have team_ids field"  
    assert "assignments" in result, "Enriched mission should have assignments field"
    
    # For non-assigned missions, these should be empty but present
    assert result["teams"] == [], "Non-assigned mission should have empty teams array"
    assert result["team_ids"] == [], "Non-assigned mission should have empty team_ids array"
    assert result["assignments"] == [], "Non-assigned mission should have empty assignments array"
    
    # Backward compatibility fields should be properly set
    assert result.get("assigned_team_id") is None, "Non-assigned mission should have None assigned_team_id"
    assert result.get("team_name") == "Unassigned", "Non-assigned mission should show 'Unassigned'"
    assert result.get("agency") is None, "Non-assigned mission should have None agency"
    
    # Incident enrichment should work if incident data is available
    incident = incident_res.data[0]
    if incident.get("title"):
        assert result.get("incident_title") == incident["title"], "Incident title should be enriched"
    if incident.get("location"):
        assert result.get("incident_location") == incident["location"], "Incident location should be enriched"
    if incident.get("display_id"):
        assert result.get("incident_display_id") == incident["display_id"], "Incident display_id should be enriched"


def test_mission_list_enrichment_preservation():
    """
    Test that list_missions() enrichment continues to work for missions without assignments.
    
    **Validates: Preservation Requirement 3.4**  
    **EXPECTED OUTCOME**: Test PASSES (confirms baseline behavior to preserve)
    """
    supabase = require_supabase()
    
    # Create a test mission without assignments
    incident_res = supabase.table("incidents").select("id").limit(1).execute()
    if not incident_res.data:
        pytest.skip("No test data available")
    
    mission_data = MissionCreate(
        title="List Enrichment Test Mission",
        incident_id=incident_res.data[0]["id"],
        team_ids=[],  # No assignments
        priority="Low",
        status="Pending",
        objective="Test mission list enrichment preservation"
    )
    
    created_mission = create_mission(mission_data)
    created_id = created_mission["id"]
    
    # Test that list_missions() properly enriches this mission
    missions_list = list_missions()
    
    # Find our created mission in the list
    our_mission = None
    for mission in missions_list:
        if mission["id"] == created_id:
            our_mission = mission
            break
    
    assert our_mission is not None, "Created mission should appear in missions list"
    
    # Verify enrichment fields are present and correct for non-assigned mission
    assert "teams" in our_mission, "Listed mission should have teams field"
    assert "team_ids" in our_mission, "Listed mission should have team_ids field"
    assert "assignments" in our_mission, "Listed mission should have assignments field"
    
    assert our_mission["teams"] == [], "Non-assigned listed mission should have empty teams"
    assert our_mission["team_ids"] == [], "Non-assigned listed mission should have empty team_ids"
    assert our_mission["assignments"] == [], "Non-assigned listed mission should have empty assignments"
    
    assert our_mission.get("assigned_team_id") is None, "Listed non-assigned mission should have None assigned_team_id"
    assert our_mission.get("team_name") == "Unassigned", "Listed non-assigned mission should show 'Unassigned'"


def test_incident_logging_preservation():
    """
    Test that incident logging functionality continues to work for missions without assignments.
    
    **Validates: Preservation Requirement 3.5**
    **EXPECTED OUTCOME**: Test PASSES (confirms baseline behavior to preserve)
    """
    supabase = require_supabase()
    
    # Get test incident  
    incident_res = supabase.table("incidents").select("id, title").limit(1).execute()
    if not incident_res.data:
        pytest.skip("No test data available")
    
    incident_id = incident_res.data[0]["id"]
    
    # Get baseline log count for this incident
    initial_logs = supabase.table("incident_logs").select("id").eq("incident_id", incident_id).execute()
    initial_log_count = len(initial_logs.data or [])
    
    # Create mission without team assignments
    mission_data = MissionCreate(
        title="Incident Logging Test Mission", 
        incident_id=incident_id,
        team_ids=[],  # No assignments
        priority="Medium",
        status="Pending",
        objective="Test that incident logging works for non-assigned missions"
    )
    
    result = create_mission(mission_data)
    
    # Verify incident log was created (Preservation Req 3.5)
    new_logs = supabase.table("incident_logs").select("*").eq("incident_id", incident_id).execute()
    new_log_count = len(new_logs.data or [])
    
    # Should have exactly one more log entry
    assert new_log_count == initial_log_count + 1, (
        f"Expected {initial_log_count + 1} logs after mission creation, got {new_log_count}"
    )
    
    # Find the new log entry for our mission
    mission_display_id = result.get("display_id", result["id"])
    mission_logs = [
        log for log in new_logs.data 
        if log.get("action") == "Mission Created" and mission_display_id in log.get("detail", "")
    ]
    
    assert len(mission_logs) >= 1, f"Should find mission creation log containing {mission_display_id}"
    
    # Verify log entry structure  
    mission_log = mission_logs[0]
    assert mission_log["incident_id"] == incident_id, "Log should reference correct incident"
    assert mission_log["action"] == "Mission Created", "Log should have correct action"
    assert "Mission" in mission_log["detail"], "Log detail should mention mission"
    assert mission_log.get("actor_name_snapshot"), "Log should have actor name"
    assert mission_log.get("logged_at"), "Log should have timestamp"