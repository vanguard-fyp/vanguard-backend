"""
Bug condition exploration test for mission assignment insertion failure.

**Validates: Requirements 2.1, 2.2, 2.4**

Property 1: Bug Condition - Mission Assignment Insertion Success

This test MUST FAIL on unfixed code to confirm the bug exists.
The test encodes the expected behavior - it will validate the fix when it passes after implementation.

Test implementation details from Bug Condition:
- input.team_ids IS NOT EMPTY 
- missionCreationSucceeds(input) 
- assignmentInsertionContainsSyntaxError() 
- NOT assignmentRecordsInserted(mission_id, input.team_ids)

The test assertions match the Expected Behavior Properties:
- assignment records successfully inserted for each team 
- proper error handling prevents silent failures
"""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from uuid import UUID, uuid4

from app.services.mission_service import create_mission
from app.models.mission import MissionCreate
from app.services.base import require_supabase


@st.composite 
def valid_mission_with_teams(draw):
    """Generate a valid mission creation request with team assignments."""
    supabase = require_supabase()
    
    # Get real incident and team IDs from database for realistic testing
    incident_res = supabase.table("incidents").select("id").limit(1).execute()
    team_res = supabase.table("rescue_teams").select("id").eq("is_active", True).limit(3).execute()
    
    if not incident_res.data or not team_res.data:
        # Fallback to UUIDs if no data (will fail validation, which is fine for bug detection)
        incident_id = str(uuid4())
        team_ids = [str(uuid4())]
    else:
        incident_id = incident_res.data[0]["id"]
        available_teams = [t["id"] for t in team_res.data]
        # Draw 1-3 teams for assignment
        team_count = draw(st.integers(min_value=1, max_value=min(len(available_teams), 3)))
        team_ids = draw(st.lists(st.sampled_from(available_teams), min_size=team_count, max_size=team_count, unique=True))
    
    return MissionCreate(
        title=draw(st.text(min_size=10, max_size=100)),
        incident_id=incident_id,
        team_ids=team_ids,  # This is the critical part - non-empty team assignment
        priority=draw(st.sampled_from(["Low", "Medium", "High", "Critical"])),
        status="Pending",
        objective=draw(st.text(min_size=10, max_size=200))
    )


@given(mission_data=valid_mission_with_teams())
@settings(max_examples=20, deadline=30000)  # Longer deadline for database operations
def test_property1_mission_assignment_insertion_success(mission_data):
    """
    Property 1: Bug Condition - Mission Assignment Insertion Success

    FOR ALL mission creation inputs where team_ids are provided and valid:
      - The create_mission function SHALL successfully insert assignment records 
        into the mission_assignments table for each team
      - Each team_id in the input SHALL result in a corresponding assignment record 
        with correct mission_id, team_id, status, and assigned_at timestamp
      - The returned mission SHALL have team_ids populated with the assigned team UUIDs
      - If insertion fails, the system SHALL raise HTTP 500 exceptions with detailed 
        error information instead of silent failures

    **CRITICAL**: This test MUST FAIL on unfixed code - failure confirms the bug exists.

    **Validates: Requirements 2.1, 2.2, 2.4**
    """
    supabase = require_supabase()
    
    # Pre-condition: Verify we have non-empty team assignments (Bug Condition requirement)
    assert mission_data.team_ids, "Bug condition requires non-empty team_ids"
    assert len(mission_data.team_ids) > 0, "Bug condition requires at least one team assignment"
    
    # Execute mission creation
    result = create_mission(mission_data)
    
    # Post-condition 1: Mission creation should succeed (missionCreationSucceeds)
    assert result is not None, "Mission creation should succeed"
    assert "id" in result, "Created mission should have an ID"
    mission_id = result["id"]
    
    # Validate mission_id is a valid UUID
    try:
        UUID(mission_id)
    except ValueError:
        pytest.fail(f"Mission ID {mission_id} is not a valid UUID")
    
    # Post-condition 2: Assignment records should be inserted for each team (NOT assignmentInsertionContainsSyntaxError)
    assignments_res = supabase.table("mission_assignments").select("*").eq("mission_id", mission_id).execute()
    assignments = assignments_res.data or []
    
    # CRITICAL ASSERTION: This should fail on unfixed code due to syntax error preventing insertion
    assert len(assignments) == len(mission_data.team_ids), (
        f"Expected {len(mission_data.team_ids)} assignment records, "
        f"but found {len(assignments)}. Assignment insertion failed!"
    )
    
    # Post-condition 3: Each team_id should have a corresponding assignment record
    assigned_team_ids = {a["team_id"] for a in assignments}
    expected_team_ids = set(mission_data.team_ids)
    
    assert assigned_team_ids == expected_team_ids, (
        f"Assignment records don't match requested teams. "
        f"Expected: {expected_team_ids}, Found: {assigned_team_ids}"
    )
    
    # Post-condition 4: Assignment records should have correct structure and status
    for assignment in assignments:
        assert assignment["mission_id"] == mission_id, (
            f"Assignment mission_id {assignment['mission_id']} doesn't match created mission {mission_id}"
        )
        assert assignment["team_id"] in mission_data.team_ids, (
            f"Assignment team_id {assignment['team_id']} not in requested teams {mission_data.team_ids}"
        )
        assert assignment["status"] == "Assigned", (
            f"Expected assignment status 'Assigned', got '{assignment['status']}'"
        )
        assert assignment["assigned_at"] is not None, (
            "Assignment should have assigned_at timestamp"
        )
    
    # Post-condition 5: Returned mission should have team_ids populated (assignmentRecordsInserted)
    returned_team_ids = result.get("team_ids", [])
    assert returned_team_ids, "Returned mission should have team_ids populated"
    assert set(returned_team_ids) == set(mission_data.team_ids), (
        f"Returned team_ids {returned_team_ids} don't match input {mission_data.team_ids}"
    )


def test_single_team_assignment_concrete_case():
    """
    Concrete test case for single team assignment to ensure reproducible failure.
    
    This test uses deterministic data to surface the exact counterexample
    that demonstrates the bug exists.
    
    **EXPECTED OUTCOME**: Test FAILS (this is correct - it proves the bug exists)
    """
    supabase = require_supabase()
    
    # Get real data for deterministic test
    incident_res = supabase.table("incidents").select("id").limit(1).execute()
    team_res = supabase.table("rescue_teams").select("id").eq("is_active", True).limit(1).execute()
    
    if not incident_res.data or not team_res.data:
        pytest.skip("No test data available - requires at least one incident and one active team")
    
    incident_id = incident_res.data[0]["id"]
    team_id = team_res.data[0]["id"]
    
    # Create test mission with single team assignment
    mission_data = MissionCreate(
        title="Bug Reproduction Test - Single Team Assignment",
        incident_id=incident_id,
        team_ids=[team_id],  # Single team assignment
        priority="Medium",
        status="Pending",
        objective="Test mission to reproduce assignment insertion bug"
    )
    
    # Execute mission creation - this should succeed for the mission itself
    result = create_mission(mission_data)
    mission_id = result["id"]
    
    # Verify assignment records exist - THIS SHOULD FAIL on unfixed code
    assignments_res = supabase.table("mission_assignments").select("*").eq("mission_id", mission_id).execute()
    assignments = assignments_res.data or []
    
    assert len(assignments) == 1, (
        f"Expected 1 assignment record for single team, but found {len(assignments)}. "
        f"This confirms the mission assignment insertion bug exists!"
    )
    
    assignment = assignments[0]
    assert assignment["team_id"] == team_id, (
        f"Assignment team_id {assignment['team_id']} doesn't match requested {team_id}"
    )
    assert assignment["mission_id"] == mission_id, (
        f"Assignment mission_id {assignment['mission_id']} doesn't match created mission {mission_id}"
    )


def test_multiple_team_assignment_concrete_case():
    """
    Concrete test case for multiple team assignment to demonstrate bug at scale.
    
    **EXPECTED OUTCOME**: Test FAILS (this is correct - it proves the bug exists)
    """
    supabase = require_supabase()
    
    # Get multiple teams for testing
    team_res = supabase.table("rescue_teams").select("id").eq("is_active", True).limit(3).execute()
    incident_res = supabase.table("incidents").select("id").limit(1).execute()
    
    if not team_res.data or len(team_res.data) < 2 or not incident_res.data:
        pytest.skip("Requires at least 2 active teams and 1 incident for testing")
    
    incident_id = incident_res.data[0]["id"]
    team_ids = [t["id"] for t in team_res.data[:2]]  # Use first 2 teams
    
    # Create test mission with multiple team assignments
    mission_data = MissionCreate(
        title="Bug Reproduction Test - Multiple Team Assignment",
        incident_id=incident_id,
        team_ids=team_ids,  # Multiple team assignments
        priority="High",
        status="Pending",
        objective="Test mission to reproduce assignment insertion bug with multiple teams"
    )
    
    # Execute mission creation
    result = create_mission(mission_data)
    mission_id = result["id"]
    
    # Verify all assignment records exist - THIS SHOULD FAIL on unfixed code
    assignments_res = supabase.table("mission_assignments").select("*").eq("mission_id", mission_id).execute()
    assignments = assignments_res.data or []
    
    assert len(assignments) == len(team_ids), (
        f"Expected {len(team_ids)} assignment records for multiple teams, but found {len(assignments)}. "
        f"This confirms the mission assignment insertion bug affects multiple team assignments!"
    )
    
    # Verify each team has an assignment
    assigned_team_ids = {a["team_id"] for a in assignments}
    expected_team_ids = set(team_ids)
    
    assert assigned_team_ids == expected_team_ids, (
        f"Not all teams got assignment records. Expected: {expected_team_ids}, Found: {assigned_team_ids}"
    )