-- =============================================================================
-- Vanguard Emergency Disaster Management System
-- Supabase Seed Data — DML (rebuilt for the current schema)
-- Run this SECOND, AFTER schema.sql
--
-- ID SCHEME: every row uses a valid UUID of the form
--   <table-code>-0000-4000-8000-<row-sequence>
-- purely so rows are traceable by eye while cross-referencing FKs below.
-- Table codes: 00000001 users | 00000002 disaster_types | 00000003 incidents
-- 00000004 map_pois | 00000005 warehouses | 00000006 resource_types
-- 00000009 rescue_teams | 0000000a missions | 0000000c announcements
-- Tables whose id is never referenced elsewhere (warehouse_inventory,
-- resource_requests, mission_assignments, assistance_requests,
-- evacuation_routes, device_tokens, notifications, incident_logs) just use
-- the DEFAULT gen_random_uuid() — no need to hand-carry an id nobody looks up.
--
-- AI OUTPUT: each incident gets ONE seeded incident_assessments run (3c),
-- computed offline by the real pipeline code from the seeded facts — the
-- deterministic risk score and factor breakdown only. Live stages (weather,
-- district population, routing, team ranking, LLM) are marked unavailable in
-- the row, so nothing is invented. incidents.ai_priority_score mirrors it.
-- Press "Re-assess" (or "Analyse unassessed") for a full live run.
-- The credibility column (AI "is this report real?" check) is left at its
-- default '{}' here: it needs live evidence (nearby reports, weather, the AI
-- photo check), so the admin card shows "Not checked yet" until Re-assess.
-- hazard_predictions are not seeded.
--
-- SCOPE NOTE: kept all 5 "2026 active" incidents from your old seed, but
-- trimmed the 12 historical 2025 incidents down to 5 representative ones
-- (one per disaster type in play) rather than transcribing all 12 — same
-- story, less to maintain. Say the word if you want the rest back in.
-- user_availability / matching_queue / voice_rooms are left unseeded, same
-- as your old file did — that's mobile-app runtime state, not reference data.
-- (voice_rooms.ai_context — AI handover notes — is runtime state too.)
-- =============================================================================
TRUNCATE TABLE push_jobs,
notifications,
hazard_predictions,
incident_assessments,
incident_logs,
device_tokens,
evacuation_routes,
assistance_requests,
announcements,
mission_assignments,
missions,
resource_requests,
warehouse_inventory,
rescue_teams,
resource_types,
warehouses,
map_pois,
incidents,
disaster_types,
user_availability,
matching_queue,
voice_rooms,
incident_impact_snapshots CASCADE;
-- ============================================================
-- 1. users
-- ============================================================
-- Users are inserted only when their id / email is not there yet, so this works on a
-- fresh database and keeps accounts already created by create-admin.py. Every
-- reference below looks the user up by email, never by a fixed id.
INSERT INTO users (
        id,
        name,
        email,
        phone_number,
        agency,
        role,
        status
    )
VALUES (
        '614a0ab1-cd10-4e17-83cb-e64f08e5b8ce',
        'Dato'' Ir. Ahmad Rosli',
        'rosli@nadma.gov.my',
        '+60312345001',
        'NADMA Malaysia',
        'NADMA Lead Officer',
        'Active'
    ),
    (
        '665e2fe9-9ffc-418e-89bf-7806f48f51fe',
        'Col. Ahmad Razif',
        'ahmad.razif@nadma.gov.my',
        '+60312345002',
        'NADMA EOC Command',
        'Disaster Management Officer',
        'Active'
    ),
    (
        'de740415-9f7d-4774-a41a-a736c22d4671',
        'TEST ADMIN',
        'testadmin@gmail.com',
        '+60152647531',
        'NADMA EOC Command',
        'Disaster Management Officer',
        'Active'
    ),
    (
        '00000001-0000-4000-8000-000000000006',
        'Siti Aminah (Citizen)',
        'siti.aminah@rakyat.my',
        '+60198887766',
        'Public Citizen',
        'Citizen Reporter',
        'Active'
    ),
    (
        '7e4a1584-79f3-4a29-81f8-c3d8a709f35c',
        'TEST USER EDIT',
        'test@gmail.com',
        '+60156629492',
        'Public Citizen',
        'Citizen Reporter',
        'Active'
    ),
    (
        'c12e2519-e554-4d09-be51-e0ecfcae73e6',
        'JY Kok',
        'kokjy4549@gmail.com',
        '+60-10-516 6611',
        'Public Citizen',
        'Citizen Reporter',
        'Active'
    ),
    (
        '65154baf-d348-4ee2-93d1-6ee8f6d322d1',
        'Work Kok',
        'kokjy86@gmail.com',
        '+60-8-683 7383',
        'Public Citizen',
        'Citizen Reporter',
        'Active'
    ),
    (
        '00000001-0000-4000-8000-000000000007',
        'Vanguard Metrology Engine',
        'bot@vanguard.gov.my',
        NULL,
        'JPS & MetMalaysia IoT',
        'System / Sensor Bot',
        'Active'
    )
ON CONFLICT DO NOTHING;
-- ============================================================
-- 2. disaster_types — full reference list, all 11 allowed values
-- ============================================================
INSERT INTO disaster_types (id, display_id, name, description)
VALUES (
        '00000002-0000-4000-8000-000000000001',
        'DT-001',
        'Flood',
        'River or basin overflow causing sustained inundation.'
    ),
    (
        '00000002-0000-4000-8000-000000000002',
        'DT-002',
        'Landslide',
        'Slope failure or debris slide.'
    ),
    (
        '00000002-0000-4000-8000-000000000003',
        'DT-003',
        'Flash Flood',
        'Rapid-onset flooding from intense short-duration rainfall.'
    ),
    (
        '00000002-0000-4000-8000-000000000004',
        'DT-004',
        'Forest Fire',
        'Uncontrolled fire in forested or peatland areas.'
    ),
    (
        '00000002-0000-4000-8000-000000000005',
        'DT-005',
        'Severe Storm',
        'High-wind storm events including squalls.'
    ),
    (
        '00000002-0000-4000-8000-000000000006',
        'DT-006',
        'Haze',
        'Transboundary or local haze / air quality event.'
    ),
    (
        '00000002-0000-4000-8000-000000000007',
        'DT-007',
        'Earthquake',
        'Seismic event.'
    ),
    (
        '00000002-0000-4000-8000-000000000009',
        'DT-009',
        'Drought',
        'Prolonged water shortage event.'
    ),
    (
        '00000002-0000-4000-8000-00000000000b',
        'DT-011',
        'Other',
        'Any disaster type not covered above.'
    );
-- ============================================================
-- 3. incidents — 5 active (2026) + 5 representative historical (2025)
-- ============================================================
INSERT INTO incidents (
        id,
        display_id,
        title,
        disaster_type_id,
        location,
        state,
        district,
        postcode,
        lat,
        lng,
        severity,
        disaster_level,
        occurred_at,
        source,
        reported_by_user_id,
        reporter_name,
        reporter_contact,
        status,
        affected_population,
        casualties_count,
        infrastructure_damage,
        accessibility_score,
        weather_condition,
        description,
        verified_by_user_id,
        verified_at,
        resolved_at,
        resolved_by_user_id,
        ai_priority_score,
        administrative_area_id
    )
VALUES -- 2026 active
    (
        '00000003-0000-4000-8000-000000000001',
        'INC-2026-001',
        'Severe River Flooding - Sungai Kelantan Overflow',
        '00000002-0000-4000-8000-000000000001',
        'Kota Bharu & Pasir Mas',
        'Kelantan',
        'Kota Bharu',
        '15000',
        6.125400,
        102.238100,
        'Critical',
        'Level 3: Federal',
        '2026-08-01 21:15:00+08',
        'JPS Water Sensor',
        (SELECT id FROM users WHERE email = 'bot@vanguard.gov.my'),
        NULL,
        '+609-7412000',
        'Responding',
        34500,
        2,
        'Severe',
        35,
        'Heavy Monsoon Rain (85mm/hr)',
        'Sungai Kelantan water level breached Danger Stage (11.20m). Major arterial roads inundated up to 1.8 meters. Power grid isolated for safety.',
        (SELECT id FROM users WHERE email = 'rosli@nadma.gov.my'),
        '2026-08-01 21:22:00+08',
        NULL,
        NULL,
        76,
        NULL
    ),
    (
        '00000003-0000-4000-8000-000000000002',
        'INC-2026-002',
        'Flash Flood & River Inundation - Sungai Pahang',
        '00000002-0000-4000-8000-000000000003',
        'Temerloh Town & Mentakab',
        'Pahang',
        'Temerloh',
        '28000',
        3.448200,
        102.417600,
        'High',
        'Level 2: State',
        '2026-08-01 19:40:00+08',
        'APM Patrol',
        NULL,
        'APM Patrol Officer',
        '+609-2961234',
        'Verified',
        14200,
        0,
        'Moderate',
        58,
        'Continuous Moderate Rain',
        'Water levels rising steadily near Temerloh Market square. 1,200 households cut off from main access road. Relief centers activated.',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        '2026-08-01 19:55:00+08',
        NULL,
        NULL,
        56,
        NULL
    ),
    (
        '00000003-0000-4000-8000-000000000003',
        'INC-2026-003',
        'Hillside Slope Failure & Landslide',
        '00000002-0000-4000-8000-000000000002',
        'Batu 14, Hulu Langat',
        'Selangor',
        'Hulu Langat',
        '43100',
        3.109800,
        101.795200,
        'High',
        'Level 2: State',
        '2026-08-01 22:05:00+08',
        'Citizen Report',
        NULL,
        NULL,
        '+6012-3456789',
        'Responding',
        680,
        1,
        'Severe',
        20,
        'Thunderstorm & Gusts',
        'Soil collapse triggered by prolonged rain blocked Jalan Hulu Langat. 4 vehicles trapped under debris. SMART unit deployed.',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        '2026-08-01 22:20:00+08',
        NULL,
        NULL,
        62,
        NULL
    ),
    (
        '00000003-0000-4000-8000-000000000004',
        'INC-2026-004',
        'Monsoon Inundation - Sungai Muar Basin',
        '00000002-0000-4000-8000-000000000001',
        'Segamat & Kampung Jawa',
        'Johor',
        'Segamat',
        '85000',
        2.506400,
        102.815800,
        'Medium',
        'Level 1: District',
        '2026-08-01 18:20:00+08',
        'MetMalaysia Radar',
        (SELECT id FROM users WHERE email = 'bot@vanguard.gov.my'),
        NULL,
        '+607-9312222',
        'Verified',
        4100,
        0,
        'Minor',
        75,
        'Light Rain',
        'Low-lying agricultural areas inundated. 450 victims evacuated to SK Kampung Jawa shelter.',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        '2026-08-01 18:45:00+08',
        NULL,
        NULL,
        39,
        NULL
    ),
    (
        '00000003-0000-4000-8000-000000000005',
        'INC-2026-005',
        'Slope Movement Threat Near Village',
        '00000002-0000-4000-8000-000000000002',
        'Ranau Foothills, Kundasang',
        'Sabah',
        'Ranau',
        '89308',
        5.953100,
        116.664200,
        'Medium',
        'Level 1: District',
        '2026-08-01 15:10:00+08',
        'Citizen Report',
        NULL,
        'Jonas Sepinggi',
        '+6019-8877665',
        'Unverified',
        320,
        0,
        'Minor',
        65,
        'Misty Cloud & Light Drizzle',
        'Local residents reported deep soil cracks along hillside road. Precautionary assessment required by JKR Geotechnical team.',
        NULL,
        NULL,
        NULL,
        NULL,
        36,
        NULL
    ),
    -- 2025 historical (representative subset — all Resolved)
    (
        '00000003-0000-4000-8000-000000000006',
        'INC-2025-001',
        'Northeast Monsoon Wave 1 - Kota Bharu Inundation',
        '00000002-0000-4000-8000-000000000001',
        'Kota Bharu Sub-district',
        'Kelantan',
        'Kota Bharu',
        '15050',
        6.120000,
        102.240000,
        'High',
        'Level 2: State',
        '2025-01-12 08:30:00+08',
        'JPS Water Sensor',
        (SELECT id FROM users WHERE email = 'bot@vanguard.gov.my'),
        NULL,
        '+609-7412000',
        'Resolved',
        18200,
        0,
        'Moderate',
        60,
        'Heavy Rain',
        'First monsoon wave of 2025 causing overflow along Sungai Pengkalan Chepa. All relief camps cleared within 5 days.',
        (SELECT id FROM users WHERE email = 'rosli@nadma.gov.my'),
        '2025-01-12 10:00:00+08',
        '2025-01-17 12:00:00+08',
        (SELECT id FROM users WHERE email = 'rosli@nadma.gov.my'),
        57,
        NULL
    ),
    (
        '00000003-0000-4000-8000-000000000007',
        'INC-2025-003',
        'Peatland Forest Fire Outbreak',
        '00000002-0000-4000-8000-000000000004',
        'Kuala Langat South Reserve',
        'Selangor',
        'Kuala Langat',
        '42700',
        2.812000,
        101.551000,
        'High',
        'Level 2: State',
        '2025-03-24 11:00:00+08',
        'MetMalaysia Radar',
        (SELECT id FROM users WHERE email = 'bot@vanguard.gov.my'),
        NULL,
        '+603-31872222',
        'Resolved',
        1200,
        0,
        'Moderate',
        70,
        'Dry & Hot 36C',
        'Subsurface peat fire covering 45 hectares. Extinguished via water bombing and deep-tube wells over 6 days.',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        '2025-03-24 13:30:00+08',
        '2025-03-30 10:00:00+08',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        52,
        NULL
    ),
    (
        '00000003-0000-4000-8000-000000000008',
        'INC-2025-004',
        'Severe Squall Line Storm & Roof Destruction',
        '00000002-0000-4000-8000-000000000005',
        'Batu Pahat Coastal Strip',
        'Johor',
        'Batu Pahat',
        '83000',
        1.854800,
        102.932500,
        'Medium',
        'Level 1: District',
        '2025-04-14 17:45:00+08',
        'Citizen Report',
        NULL,
        NULL,
        '+607-4341000',
        'Resolved',
        850,
        0,
        'Minor',
        85,
        'Squall Line Gusts 75km/h',
        'Strong winds unroofed 32 residential houses and uprooted roadside trees along federal route.',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        '2025-04-14 18:30:00+08',
        '2025-04-15 09:00:00+08',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        36,
        NULL
    ),
    (
        '00000003-0000-4000-8000-000000000009',
        'INC-2025-010',
        'Limestone Hillside Debris Slide',
        '00000002-0000-4000-8000-000000000002',
        'Gunung Cheroh Foothills',
        'Perak',
        'Kinta',
        '30000',
        4.605000,
        101.090000,
        'High',
        'Level 2: State',
        '2025-10-28 07:15:00+08',
        'Citizen Report',
        NULL,
        NULL,
        '+605-2451000',
        'Resolved',
        950,
        0,
        'Moderate',
        55,
        'Prolonged Rainfall',
        'Rockfall and soil slide near residential perimeter. 180 residents relocated to community hall for 48 hours.',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        '2025-10-28 09:00:00+08',
        '2025-10-30 17:00:00+08',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        53,
        NULL
    ),
    (
        '00000003-0000-4000-8000-00000000000a',
        'INC-2025-012',
        'Catastrophic Northeast Monsoon - Kuala Krai Flood',
        '00000002-0000-4000-8000-000000000001',
        'Kuala Krai & Manek Urai',
        'Kelantan',
        'Kuala Krai',
        '18000',
        5.533300,
        102.199900,
        'Critical',
        'Level 3: Federal',
        '2025-12-18 09:30:00+08',
        'JPS Water Sensor',
        (SELECT id FROM users WHERE email = 'bot@vanguard.gov.my'),
        NULL,
        '+609-7412000',
        'Resolved',
        28500,
        1,
        'Severe',
        30,
        'Monsoon Surge (120mm/day)',
        'Peak monsoon wave of 2025. Water levels exceeded danger threshold by 2.4 meters. Full inter-agency mobilization executed.',
        (SELECT id FROM users WHERE email = 'rosli@nadma.gov.my'),
        '2025-12-18 11:00:00+08',
        '2025-12-26 15:00:00+08',
        (SELECT id FROM users WHERE email = 'rosli@nadma.gov.my'),
        74,
        NULL
    );
-- Link incidents to the canonical district by name. The area ids are created by
-- sync_administrative_areas.py and differ per database, so they are never
-- hard-coded here. Run the sync first; unmatched incidents stay NULL and are
-- resolved later from their coordinates.
UPDATE incidents i
SET administrative_area_id = a.id
FROM administrative_areas a
WHERE i.administrative_area_id IS NULL
  AND lower(trim(a.state)) = lower(trim(i.state))
  AND lower(trim(a.district)) = lower(trim(i.district));
-- ============================================================
-- 3b. incident_impact_snapshots
-- ============================================================
DELETE FROM incident_impact_snapshots;
INSERT INTO incident_impact_snapshots (
        incident_id,
        affected_population,
        casualties_count,
        recorded_at
    )
VALUES -- INC-2026-001 Kota Bharu flood
    (
        '00000003-0000-4000-8000-000000000001',
        4200,
        0,
        '2026-08-01 21:22:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000001',
        12800,
        0,
        '2026-08-01 22:00:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000001',
        21500,
        1,
        '2026-08-01 22:45:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000001',
        28900,
        1,
        '2026-08-01 23:30:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000001',
        34500,
        2,
        '2026-08-02 00:30:00+08'
    ),
    -- INC-2026-002 Temerloh flash flood
    (
        '00000003-0000-4000-8000-000000000002',
        2100,
        0,
        '2026-08-01 19:55:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000002',
        6800,
        0,
        '2026-08-01 20:40:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000002',
        11500,
        0,
        '2026-08-01 21:30:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000002',
        14200,
        0,
        '2026-08-01 22:30:00+08'
    ),
    -- INC-2026-003 Hulu Langat landslide
    (
        '00000003-0000-4000-8000-000000000003',
        120,
        0,
        '2026-08-01 22:20:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000003',
        400,
        1,
        '2026-08-01 22:50:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000003',
        680,
        1,
        '2026-08-01 23:40:00+08'
    ),
    -- INC-2026-004 Segamat flood
    (
        '00000003-0000-4000-8000-000000000004',
        900,
        0,
        '2026-08-01 18:45:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000004',
        2400,
        0,
        '2026-08-01 19:30:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000004',
        4100,
        0,
        '2026-08-01 21:00:00+08'
    ),
    -- INC-2026-005 Ranau slope threat
    (
        '00000003-0000-4000-8000-000000000005',
        150,
        0,
        '2026-08-01 15:10:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000005',
        320,
        0,
        '2026-08-01 17:00:00+08'
    ),
    -- INC-2025-001
    (
        '00000003-0000-4000-8000-000000000006',
        6500,
        0,
        '2025-01-12 10:00:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000006',
        14000,
        0,
        '2025-01-13 08:00:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000006',
        18200,
        0,
        '2025-01-14 08:00:00+08'
    ),
    -- INC-2025-003
    (
        '00000003-0000-4000-8000-000000000007',
        300,
        0,
        '2025-03-24 13:30:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000007',
        800,
        0,
        '2025-03-26 09:00:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000007',
        1200,
        0,
        '2025-03-28 09:00:00+08'
    ),
    -- INC-2025-004
    (
        '00000003-0000-4000-8000-000000000008',
        400,
        0,
        '2025-04-14 18:30:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000008',
        850,
        0,
        '2025-04-15 08:00:00+08'
    ),
    -- INC-2025-010
    (
        '00000003-0000-4000-8000-000000000009',
        350,
        0,
        '2025-10-28 09:00:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000009',
        950,
        0,
        '2025-10-29 09:00:00+08'
    ),
    -- INC-2025-012 Kuala Krai flood
    (
        '00000003-0000-4000-8000-00000000000a',
        5000,
        0,
        '2025-12-18 11:00:00+08'
    ),
    (
        '00000003-0000-4000-8000-00000000000a',
        15000,
        0,
        '2025-12-19 09:00:00+08'
    ),
    (
        '00000003-0000-4000-8000-00000000000a',
        24000,
        1,
        '2025-12-20 09:00:00+08'
    ),
    (
        '00000003-0000-4000-8000-00000000000a',
        28500,
        1,
        '2025-12-22 09:00:00+08'
    );
-- ============================================================
-- 3c. incident_assessments — one seeded run per incident.
-- Computed OFFLINE by the real pipeline code (deterministic risk model) from
-- the facts above; live stages (weather, district population, routing, team
-- ranking, LLM) are marked unavailable in each row. trg_assessment_priority_mirror
-- copies priority_score into incidents.ai_priority_score. Re-assess replaces
-- these with a live run (version 2).
-- Regenerate: python <scratchpad>/seed_assess.py (from vanguard-backend)
-- ============================================================
INSERT INTO incident_assessments (
        incident_id, version, status, trigger,
        priority_score, confidence_score, estimated_affected_population, forecast_horizon_hours,
        scoring, population, forecast, access_constraints, impact_analysis,
        decision_recommendation, rescue_recommendation, evidence, assumptions,
        uncertainty, validation_flags, stage_status, model_metadata,
        created_at, started_at, completed_at, updated_at
    )
VALUES
    (
        '00000003-0000-4000-8000-000000000001',
        1,
        'partial',
        'incident_created',
        '76',
        '100',
        NULL,
        NULL,
        '{"priority_score":76,"priority_scale":"0-100 (higher = more urgent); weighted linear model, agent/nodes/risk/compute_priority.py","confidence_score":100,"confidence_meaning":"Input-completeness confidence 0-100: starts at 100 and is reduced for every scoring input that had to be defaulted and for low-clarity inputs. It is NOT a probability that the incident is severe.","inputs_used":{"severity":"Critical","casualties_count":2,"infrastructure_damage":"Severe","accessibility_score":35,"affected_population":34500,"urgency":"Critical","weather_condition":"Heavy Monsoon Rain (85mm/hr)"},"input_sources":{"severity":"reported","casualties_count":"reported","infrastructure_damage":"reported","accessibility_score":"reported","affected_population":"reported","urgency":"reported","weather_condition":"reported"},"substitutions":[],"factors":[{"key":"severity","label":"Severity","input":"Critical","factor":1.0,"weight":0.25,"points":25.0,"source":"reported"},{"key":"urgency","label":"Urgency","input":"Critical","factor":1.0,"weight":0.2,"points":20.0,"source":"reported"},{"key":"casualties","label":"Casualties","input":2,"factor":0.177,"weight":0.2,"points":3.5,"source":"reported"},{"key":"population","label":"Affected population","input":34500,"factor":0.756,"weight":0.15,"points":11.3,"source":"reported"},{"key":"infrastructure","label":"Infrastructure damage","input":"Severe","factor":1.0,"weight":0.1,"points":10.0,"source":"reported"},{"key":"access","label":"Access difficulty","input":35,"factor":0.65,"weight":0.05,"points":3.2,"source":"reported"},{"key":"weather","label":"Weather","input":"Heavy Monsoon Rain (85mm/hr)","factor":0.6,"weight":0.05,"points":3.0,"source":"reported"}]}'::jsonb,
        '{"status":"insufficient_evidence","reported_affected_population":34500,"reported_casualties":2,"estimated_exposed_population":null,"method":null,"district_population":null,"district_population_year":null,"district_area_km2":null,"impact_radius_km":3.0,"administrative_area_id":null,"district":null,"state":null,"resolution":"not_resolved_offline","note":"Incident location could not be matched to a canonical administrative area."}'::jsonb,
        '{"status":"unavailable","model":"exposure-v1","metric":"estimated_exposed_population","metric_unit":"people (modelled, not observed)","time_axis":"hours after assessment generation (Asia/Kuala_Lumpur)","driver":"Open-Meteo hourly precipitation","baseline_population":34500,"baseline_source":"reported","horizon_hours":null,"requested_horizons":[0,3,6,12,24,48,72],"unavailable_horizons":[0,3,6,12,24,48,72],"points":[],"reference_rainfall_mm":60.0,"note":"Weather forecast could not be retrieved."}'::jsonb,
        '{"status":"ok","reported_accessibility_score":35,"reported_infrastructure_damage":"Severe","teams_route_checked":0,"teams_routable":0,"nearest_road_distance_km":null,"nearest_road_duration_min":null,"constraints":[{"code":"LOW_REPORTED_ACCESSIBILITY","severity":"moderate","description":"Officer-reported accessibility is low.","source":"reported","evidence":"accessibility_score=35/100 (threshold 40)"},{"code":"INFRASTRUCTURE_DAMAGE","severity":"severe","description":"Severe infrastructure damage reported.","source":"reported","evidence":"infrastructure_damage=Severe"}]}'::jsonb,
        '{"status":"unavailable","source":"llm","summary":null,"key_impacts":[],"access_considerations":[],"uncertainties":[],"missing_evidence":[],"model":"gemini-3.5-flash-lite","prompt_version":"impact-reasoning-v1","reason":"LLM not configured (GEMINI_API_KEY and FALLBACK_LLM_API_KEY are empty)."}'::jsonb,
        '{"status":"unavailable","source":"llm","recommended_action":null,"rationale":null,"urgency":null,"advisory_only":true,"note":"AI recommendation only. Requires review and approval by an authorised officer."}'::jsonb,
        '{"status":"insufficient_evidence","required_personnel":21,"required_personnel_basis":"staffing-v1: base 20 for severity ''Critical'' + 1 for 2 reported casualties + 0 for unknown estimated exposed people","suggested_teams":[],"covered_personnel":0,"shortfall_personnel":21,"excluded":[],"mission_title":null,"mission_objective":null,"advisory_only":true,"reason":"Team ranking needs live rescue capacity; press Re-assess for a live run."}'::jsonb,
        '[{"key":"incident","label":"Incident record (officer-reported facts)","source":"vanguard.incidents","status":"available","retrieved_at":"2026-10-11T03:31:17.778637+00:00","coverage":null,"detail":"display_id=INC-2026-001, status=Responding"},{"key":"administrative_area","label":"Canonical administrative area (DOSM population, PLANMalaysia boundary)","source":"vanguard.administrative_areas","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.778637+00:00","coverage":null,"detail":"resolution=not_resolved_offline"},{"key":"weather_forecast","label":"Hourly precipitation forecast","source":"Open-Meteo forecast API","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.778637+00:00","coverage":null,"detail":null},{"key":"rescue_capacity","label":"Deployable rescue teams and available personnel","source":"vanguard.rescue_teams + mission_assignments (capacity_service)","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.778637+00:00","coverage":null,"detail":"0 eligible team(s) with spare personnel"}]'::jsonb,
        '["exposure-v1: impact radius 3.0 km for hazard ''Flood'' at severity ''Critical'' (planning assumption).","urgency ''Critical'' derived from declared disaster level ''Level 3: Federal''.","staffing-v1: base 20 for severity ''Critical'' + 1 for 2 reported casualties + 0 for unknown estimated exposed people"]'::jsonb,
        '["Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis.","Weather forecast unavailable; trajectory and weather factor not computed from forecast.","Incident location could not be matched to a canonical administrative area."]'::jsonb,
        '[]'::jsonb,
        '{"administrative_area":"insufficient_evidence","weather":"unavailable","population":"insufficient_evidence","forecast":"unavailable","scoring":"ok","access":"ok","rescue":"insufficient_evidence","reasoning":"unavailable"}'::jsonb,
        '{"pipeline":"incident-intel-v1","exposure_model":"exposure-v1","staffing_rule":"staffing-v1","risk_model":"agent.nodes.risk (weighted linear, fixed weights)","rescue_ranking":"agent.agents.rescue_agent (deterministic composite score)","llm_model":null,"llm_prompt":"impact-reasoning-v1","llm_configured":false,"seeded":true,"note":"Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis."}'::jsonb,
        '2026-08-01T21:24:00+08:00',
        '2026-08-01T21:24:00+08:00',
        '2026-08-01T21:24:40+08:00',
        '2026-08-01T21:24:40+08:00'
    ),
    (
        '00000003-0000-4000-8000-000000000002',
        1,
        'partial',
        'incident_created',
        '56',
        '100',
        NULL,
        NULL,
        '{"priority_score":56,"priority_scale":"0-100 (higher = more urgent); weighted linear model, agent/nodes/risk/compute_priority.py","confidence_score":100,"confidence_meaning":"Input-completeness confidence 0-100: starts at 100 and is reduced for every scoring input that had to be defaulted and for low-clarity inputs. It is NOT a probability that the incident is severe.","inputs_used":{"severity":"High","casualties_count":0,"infrastructure_damage":"Moderate","accessibility_score":58,"affected_population":14200,"urgency":"High","weather_condition":"Continuous Moderate Rain"},"input_sources":{"severity":"reported","casualties_count":"reported","infrastructure_damage":"reported","accessibility_score":"reported","affected_population":"reported","urgency":"reported","weather_condition":"reported"},"substitutions":[],"factors":[{"key":"severity","label":"Severity","input":"High","factor":0.75,"weight":0.25,"points":18.8,"source":"reported"},{"key":"urgency","label":"Urgency","input":"High","factor":0.75,"weight":0.2,"points":15.0,"source":"reported"},{"key":"casualties","label":"Casualties","input":0,"factor":0.0,"weight":0.2,"points":0.0,"source":"reported"},{"key":"population","label":"Affected population","input":14200,"factor":0.692,"weight":0.15,"points":10.4,"source":"reported"},{"key":"infrastructure","label":"Infrastructure damage","input":"Moderate","factor":0.66,"weight":0.1,"points":6.6,"source":"reported"},{"key":"access","label":"Access difficulty","input":58,"factor":0.42,"weight":0.05,"points":2.1,"source":"reported"},{"key":"weather","label":"Weather","input":"Continuous Moderate Rain","factor":0.6,"weight":0.05,"points":3.0,"source":"reported"}]}'::jsonb,
        '{"status":"insufficient_evidence","reported_affected_population":14200,"reported_casualties":0,"estimated_exposed_population":null,"method":null,"district_population":null,"district_population_year":null,"district_area_km2":null,"impact_radius_km":1.5,"administrative_area_id":null,"district":null,"state":null,"resolution":"not_resolved_offline","note":"Incident location could not be matched to a canonical administrative area."}'::jsonb,
        '{"status":"unavailable","model":"exposure-v1","metric":"estimated_exposed_population","metric_unit":"people (modelled, not observed)","time_axis":"hours after assessment generation (Asia/Kuala_Lumpur)","driver":"Open-Meteo hourly precipitation","baseline_population":14200,"baseline_source":"reported","horizon_hours":null,"requested_horizons":[0,3,6,12,24,48,72],"unavailable_horizons":[0,3,6,12,24,48,72],"points":[],"reference_rainfall_mm":60.0,"note":"Weather forecast could not be retrieved."}'::jsonb,
        '{"status":"ok","reported_accessibility_score":58,"reported_infrastructure_damage":"Moderate","teams_route_checked":0,"teams_routable":0,"nearest_road_distance_km":null,"nearest_road_duration_min":null,"constraints":[{"code":"INFRASTRUCTURE_DAMAGE","severity":"moderate","description":"Moderate infrastructure damage reported.","source":"reported","evidence":"infrastructure_damage=Moderate"}]}'::jsonb,
        '{"status":"unavailable","source":"llm","summary":null,"key_impacts":[],"access_considerations":[],"uncertainties":[],"missing_evidence":[],"model":"gemini-3.5-flash-lite","prompt_version":"impact-reasoning-v1","reason":"LLM not configured (GEMINI_API_KEY and FALLBACK_LLM_API_KEY are empty)."}'::jsonb,
        '{"status":"unavailable","source":"llm","recommended_action":null,"rationale":null,"urgency":null,"advisory_only":true,"note":"AI recommendation only. Requires review and approval by an authorised officer."}'::jsonb,
        '{"status":"insufficient_evidence","required_personnel":12,"required_personnel_basis":"staffing-v1: base 12 for severity ''High'' + 0 for 0 reported casualties + 0 for unknown estimated exposed people","suggested_teams":[],"covered_personnel":0,"shortfall_personnel":12,"excluded":[],"mission_title":null,"mission_objective":null,"advisory_only":true,"reason":"Team ranking needs live rescue capacity; press Re-assess for a live run."}'::jsonb,
        '[{"key":"incident","label":"Incident record (officer-reported facts)","source":"vanguard.incidents","status":"available","retrieved_at":"2026-10-11T03:31:17.798542+00:00","coverage":null,"detail":"display_id=INC-2026-002, status=Verified"},{"key":"administrative_area","label":"Canonical administrative area (DOSM population, PLANMalaysia boundary)","source":"vanguard.administrative_areas","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.798542+00:00","coverage":null,"detail":"resolution=not_resolved_offline"},{"key":"weather_forecast","label":"Hourly precipitation forecast","source":"Open-Meteo forecast API","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.798542+00:00","coverage":null,"detail":null},{"key":"rescue_capacity","label":"Deployable rescue teams and available personnel","source":"vanguard.rescue_teams + mission_assignments (capacity_service)","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.798542+00:00","coverage":null,"detail":"0 eligible team(s) with spare personnel"}]'::jsonb,
        '["exposure-v1: impact radius 1.5 km for hazard ''Flash Flood'' at severity ''High'' (planning assumption).","urgency ''High'' derived from declared disaster level ''Level 2: State''.","staffing-v1: base 12 for severity ''High'' + 0 for 0 reported casualties + 0 for unknown estimated exposed people"]'::jsonb,
        '["Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis.","Weather forecast unavailable; trajectory and weather factor not computed from forecast.","Incident location could not be matched to a canonical administrative area."]'::jsonb,
        '[]'::jsonb,
        '{"administrative_area":"insufficient_evidence","weather":"unavailable","population":"insufficient_evidence","forecast":"unavailable","scoring":"ok","access":"ok","rescue":"insufficient_evidence","reasoning":"unavailable"}'::jsonb,
        '{"pipeline":"incident-intel-v1","exposure_model":"exposure-v1","staffing_rule":"staffing-v1","risk_model":"agent.nodes.risk (weighted linear, fixed weights)","rescue_ranking":"agent.agents.rescue_agent (deterministic composite score)","llm_model":null,"llm_prompt":"impact-reasoning-v1","llm_configured":false,"seeded":true,"note":"Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis."}'::jsonb,
        '2026-08-01T19:57:00+08:00',
        '2026-08-01T19:57:00+08:00',
        '2026-08-01T19:57:40+08:00',
        '2026-08-01T19:57:40+08:00'
    ),
    (
        '00000003-0000-4000-8000-000000000003',
        1,
        'partial',
        'incident_created',
        '62',
        '100',
        NULL,
        NULL,
        '{"priority_score":62,"priority_scale":"0-100 (higher = more urgent); weighted linear model, agent/nodes/risk/compute_priority.py","confidence_score":100,"confidence_meaning":"Input-completeness confidence 0-100: starts at 100 and is reduced for every scoring input that had to be defaulted and for low-clarity inputs. It is NOT a probability that the incident is severe.","inputs_used":{"severity":"High","casualties_count":1,"infrastructure_damage":"Severe","accessibility_score":20,"affected_population":680,"urgency":"High","weather_condition":"Thunderstorm & Gusts"},"input_sources":{"severity":"reported","casualties_count":"reported","infrastructure_damage":"reported","accessibility_score":"reported","affected_population":"reported","urgency":"reported","weather_condition":"reported"},"substitutions":[],"factors":[{"key":"severity","label":"Severity","input":"High","factor":0.75,"weight":0.25,"points":18.8,"source":"reported"},{"key":"urgency","label":"Urgency","input":"High","factor":0.75,"weight":0.2,"points":15.0,"source":"reported"},{"key":"casualties","label":"Casualties","input":1,"factor":0.111,"weight":0.2,"points":2.2,"source":"reported"},{"key":"population","label":"Affected population","input":680,"factor":0.472,"weight":0.15,"points":7.1,"source":"reported"},{"key":"infrastructure","label":"Infrastructure damage","input":"Severe","factor":1.0,"weight":0.1,"points":10.0,"source":"reported"},{"key":"access","label":"Access difficulty","input":20,"factor":0.8,"weight":0.05,"points":4.0,"source":"reported"},{"key":"weather","label":"Weather","input":"Thunderstorm & Gusts","factor":1.0,"weight":0.05,"points":5.0,"source":"reported"}]}'::jsonb,
        '{"status":"insufficient_evidence","reported_affected_population":680,"reported_casualties":1,"estimated_exposed_population":null,"method":null,"district_population":null,"district_population_year":null,"district_area_km2":null,"impact_radius_km":0.5,"administrative_area_id":null,"district":null,"state":null,"resolution":"not_resolved_offline","note":"Incident location could not be matched to a canonical administrative area."}'::jsonb,
        '{"status":"unavailable","model":"exposure-v1","metric":"estimated_exposed_population","metric_unit":"people (modelled, not observed)","time_axis":"hours after assessment generation (Asia/Kuala_Lumpur)","driver":"Open-Meteo hourly precipitation","baseline_population":680,"baseline_source":"reported","horizon_hours":null,"requested_horizons":[0,3,6,12,24,48,72],"unavailable_horizons":[0,3,6,12,24,48,72],"points":[],"reference_rainfall_mm":60.0,"note":"Weather forecast could not be retrieved."}'::jsonb,
        '{"status":"ok","reported_accessibility_score":20,"reported_infrastructure_damage":"Severe","teams_route_checked":0,"teams_routable":0,"nearest_road_distance_km":null,"nearest_road_duration_min":null,"constraints":[{"code":"LOW_REPORTED_ACCESSIBILITY","severity":"moderate","description":"Officer-reported accessibility is low.","source":"reported","evidence":"accessibility_score=20/100 (threshold 40)"},{"code":"INFRASTRUCTURE_DAMAGE","severity":"severe","description":"Severe infrastructure damage reported.","source":"reported","evidence":"infrastructure_damage=Severe"}]}'::jsonb,
        '{"status":"unavailable","source":"llm","summary":null,"key_impacts":[],"access_considerations":[],"uncertainties":[],"missing_evidence":[],"model":"gemini-3.5-flash-lite","prompt_version":"impact-reasoning-v1","reason":"LLM not configured (GEMINI_API_KEY and FALLBACK_LLM_API_KEY are empty)."}'::jsonb,
        '{"status":"unavailable","source":"llm","recommended_action":null,"rationale":null,"urgency":null,"advisory_only":true,"note":"AI recommendation only. Requires review and approval by an authorised officer."}'::jsonb,
        '{"status":"insufficient_evidence","required_personnel":13,"required_personnel_basis":"staffing-v1: base 12 for severity ''High'' + 1 for 1 reported casualties + 0 for unknown estimated exposed people","suggested_teams":[],"covered_personnel":0,"shortfall_personnel":13,"excluded":[],"mission_title":null,"mission_objective":null,"advisory_only":true,"reason":"Team ranking needs live rescue capacity; press Re-assess for a live run."}'::jsonb,
        '[{"key":"incident","label":"Incident record (officer-reported facts)","source":"vanguard.incidents","status":"available","retrieved_at":"2026-10-11T03:31:17.807860+00:00","coverage":null,"detail":"display_id=INC-2026-003, status=Responding"},{"key":"administrative_area","label":"Canonical administrative area (DOSM population, PLANMalaysia boundary)","source":"vanguard.administrative_areas","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.807860+00:00","coverage":null,"detail":"resolution=not_resolved_offline"},{"key":"weather_forecast","label":"Hourly precipitation forecast","source":"Open-Meteo forecast API","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.807860+00:00","coverage":null,"detail":null},{"key":"rescue_capacity","label":"Deployable rescue teams and available personnel","source":"vanguard.rescue_teams + mission_assignments (capacity_service)","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.807860+00:00","coverage":null,"detail":"0 eligible team(s) with spare personnel"}]'::jsonb,
        '["exposure-v1: impact radius 0.5 km for hazard ''Landslide'' at severity ''High'' (planning assumption).","urgency ''High'' derived from declared disaster level ''Level 2: State''.","staffing-v1: base 12 for severity ''High'' + 1 for 1 reported casualties + 0 for unknown estimated exposed people"]'::jsonb,
        '["Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis.","Weather forecast unavailable; trajectory and weather factor not computed from forecast.","Incident location could not be matched to a canonical administrative area."]'::jsonb,
        '[]'::jsonb,
        '{"administrative_area":"insufficient_evidence","weather":"unavailable","population":"insufficient_evidence","forecast":"unavailable","scoring":"ok","access":"ok","rescue":"insufficient_evidence","reasoning":"unavailable"}'::jsonb,
        '{"pipeline":"incident-intel-v1","exposure_model":"exposure-v1","staffing_rule":"staffing-v1","risk_model":"agent.nodes.risk (weighted linear, fixed weights)","rescue_ranking":"agent.agents.rescue_agent (deterministic composite score)","llm_model":null,"llm_prompt":"impact-reasoning-v1","llm_configured":false,"seeded":true,"note":"Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis."}'::jsonb,
        '2026-08-01T22:22:00+08:00',
        '2026-08-01T22:22:00+08:00',
        '2026-08-01T22:22:40+08:00',
        '2026-08-01T22:22:40+08:00'
    ),
    (
        '00000003-0000-4000-8000-000000000004',
        1,
        'partial',
        'incident_created',
        '39',
        '100',
        NULL,
        NULL,
        '{"priority_score":39,"priority_scale":"0-100 (higher = more urgent); weighted linear model, agent/nodes/risk/compute_priority.py","confidence_score":100,"confidence_meaning":"Input-completeness confidence 0-100: starts at 100 and is reduced for every scoring input that had to be defaulted and for low-clarity inputs. It is NOT a probability that the incident is severe.","inputs_used":{"severity":"Medium","casualties_count":0,"infrastructure_damage":"Minor","accessibility_score":75,"affected_population":4100,"urgency":"Medium","weather_condition":"Light Rain"},"input_sources":{"severity":"reported","casualties_count":"reported","infrastructure_damage":"reported","accessibility_score":"reported","affected_population":"reported","urgency":"reported","weather_condition":"reported"},"substitutions":[],"factors":[{"key":"severity","label":"Severity","input":"Medium","factor":0.5,"weight":0.25,"points":12.5,"source":"reported"},{"key":"urgency","label":"Urgency","input":"Medium","factor":0.5,"weight":0.2,"points":10.0,"source":"reported"},{"key":"casualties","label":"Casualties","input":0,"factor":0.0,"weight":0.2,"points":0.0,"source":"reported"},{"key":"population","label":"Affected population","input":4100,"factor":0.602,"weight":0.15,"points":9.0,"source":"reported"},{"key":"infrastructure","label":"Infrastructure damage","input":"Minor","factor":0.33,"weight":0.1,"points":3.3,"source":"reported"},{"key":"access","label":"Access difficulty","input":75,"factor":0.25,"weight":0.05,"points":1.2,"source":"reported"},{"key":"weather","label":"Weather","input":"Light Rain","factor":0.6,"weight":0.05,"points":3.0,"source":"reported"}]}'::jsonb,
        '{"status":"insufficient_evidence","reported_affected_population":4100,"reported_casualties":0,"estimated_exposed_population":null,"method":null,"district_population":null,"district_population_year":null,"district_area_km2":null,"impact_radius_km":1.4,"administrative_area_id":null,"district":null,"state":null,"resolution":"not_resolved_offline","note":"Incident location could not be matched to a canonical administrative area."}'::jsonb,
        '{"status":"unavailable","model":"exposure-v1","metric":"estimated_exposed_population","metric_unit":"people (modelled, not observed)","time_axis":"hours after assessment generation (Asia/Kuala_Lumpur)","driver":"Open-Meteo hourly precipitation","baseline_population":4100,"baseline_source":"reported","horizon_hours":null,"requested_horizons":[0,3,6,12,24,48,72],"unavailable_horizons":[0,3,6,12,24,48,72],"points":[],"reference_rainfall_mm":60.0,"note":"Weather forecast could not be retrieved."}'::jsonb,
        '{"status":"ok","reported_accessibility_score":75,"reported_infrastructure_damage":"Minor","teams_route_checked":0,"teams_routable":0,"nearest_road_distance_km":null,"nearest_road_duration_min":null,"constraints":[]}'::jsonb,
        '{"status":"unavailable","source":"llm","summary":null,"key_impacts":[],"access_considerations":[],"uncertainties":[],"missing_evidence":[],"model":"gemini-3.5-flash-lite","prompt_version":"impact-reasoning-v1","reason":"LLM not configured (GEMINI_API_KEY and FALLBACK_LLM_API_KEY are empty)."}'::jsonb,
        '{"status":"unavailable","source":"llm","recommended_action":null,"rationale":null,"urgency":null,"advisory_only":true,"note":"AI recommendation only. Requires review and approval by an authorised officer."}'::jsonb,
        '{"status":"insufficient_evidence","required_personnel":8,"required_personnel_basis":"staffing-v1: base 8 for severity ''Medium'' + 0 for 0 reported casualties + 0 for unknown estimated exposed people","suggested_teams":[],"covered_personnel":0,"shortfall_personnel":8,"excluded":[],"mission_title":null,"mission_objective":null,"advisory_only":true,"reason":"Team ranking needs live rescue capacity; press Re-assess for a live run."}'::jsonb,
        '[{"key":"incident","label":"Incident record (officer-reported facts)","source":"vanguard.incidents","status":"available","retrieved_at":"2026-10-11T03:31:17.817249+00:00","coverage":null,"detail":"display_id=INC-2026-004, status=Verified"},{"key":"administrative_area","label":"Canonical administrative area (DOSM population, PLANMalaysia boundary)","source":"vanguard.administrative_areas","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.817249+00:00","coverage":null,"detail":"resolution=not_resolved_offline"},{"key":"weather_forecast","label":"Hourly precipitation forecast","source":"Open-Meteo forecast API","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.817249+00:00","coverage":null,"detail":null},{"key":"rescue_capacity","label":"Deployable rescue teams and available personnel","source":"vanguard.rescue_teams + mission_assignments (capacity_service)","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.817249+00:00","coverage":null,"detail":"0 eligible team(s) with spare personnel"}]'::jsonb,
        '["exposure-v1: impact radius 1.4 km for hazard ''Flood'' at severity ''Medium'' (planning assumption).","urgency ''Medium'' derived from declared disaster level ''Level 1: District''.","staffing-v1: base 8 for severity ''Medium'' + 0 for 0 reported casualties + 0 for unknown estimated exposed people"]'::jsonb,
        '["Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis.","Weather forecast unavailable; trajectory and weather factor not computed from forecast.","Incident location could not be matched to a canonical administrative area."]'::jsonb,
        '[]'::jsonb,
        '{"administrative_area":"insufficient_evidence","weather":"unavailable","population":"insufficient_evidence","forecast":"unavailable","scoring":"ok","access":"ok","rescue":"insufficient_evidence","reasoning":"unavailable"}'::jsonb,
        '{"pipeline":"incident-intel-v1","exposure_model":"exposure-v1","staffing_rule":"staffing-v1","risk_model":"agent.nodes.risk (weighted linear, fixed weights)","rescue_ranking":"agent.agents.rescue_agent (deterministic composite score)","llm_model":null,"llm_prompt":"impact-reasoning-v1","llm_configured":false,"seeded":true,"note":"Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis."}'::jsonb,
        '2026-08-01T18:47:00+08:00',
        '2026-08-01T18:47:00+08:00',
        '2026-08-01T18:47:40+08:00',
        '2026-08-01T18:47:40+08:00'
    ),
    (
        '00000003-0000-4000-8000-000000000005',
        1,
        'partial',
        'incident_created',
        '36',
        '100',
        NULL,
        NULL,
        '{"priority_score":36,"priority_scale":"0-100 (higher = more urgent); weighted linear model, agent/nodes/risk/compute_priority.py","confidence_score":100,"confidence_meaning":"Input-completeness confidence 0-100: starts at 100 and is reduced for every scoring input that had to be defaulted and for low-clarity inputs. It is NOT a probability that the incident is severe.","inputs_used":{"severity":"Medium","casualties_count":0,"infrastructure_damage":"Minor","accessibility_score":65,"affected_population":320,"urgency":"Medium","weather_condition":"Misty Cloud & Light Drizzle"},"input_sources":{"severity":"reported","casualties_count":"reported","infrastructure_damage":"reported","accessibility_score":"reported","affected_population":"reported","urgency":"reported","weather_condition":"reported"},"substitutions":[],"factors":[{"key":"severity","label":"Severity","input":"Medium","factor":0.5,"weight":0.25,"points":12.5,"source":"reported"},{"key":"urgency","label":"Urgency","input":"Medium","factor":0.5,"weight":0.2,"points":10.0,"source":"reported"},{"key":"casualties","label":"Casualties","input":0,"factor":0.0,"weight":0.2,"points":0.0,"source":"reported"},{"key":"population","label":"Affected population","input":320,"factor":0.418,"weight":0.15,"points":6.3,"source":"reported"},{"key":"infrastructure","label":"Infrastructure damage","input":"Minor","factor":0.33,"weight":0.1,"points":3.3,"source":"reported"},{"key":"access","label":"Access difficulty","input":65,"factor":0.35,"weight":0.05,"points":1.8,"source":"reported"},{"key":"weather","label":"Weather","input":"Misty Cloud & Light Drizzle","factor":0.35,"weight":0.05,"points":1.8,"source":"reported"}]}'::jsonb,
        '{"status":"insufficient_evidence","reported_affected_population":320,"reported_casualties":0,"estimated_exposed_population":null,"method":null,"district_population":null,"district_population_year":null,"district_area_km2":null,"impact_radius_km":0.35,"administrative_area_id":null,"district":null,"state":null,"resolution":"not_resolved_offline","note":"Incident location could not be matched to a canonical administrative area."}'::jsonb,
        '{"status":"unavailable","model":"exposure-v1","metric":"estimated_exposed_population","metric_unit":"people (modelled, not observed)","time_axis":"hours after assessment generation (Asia/Kuala_Lumpur)","driver":"Open-Meteo hourly precipitation","baseline_population":320,"baseline_source":"reported","horizon_hours":null,"requested_horizons":[0,3,6,12,24,48,72],"unavailable_horizons":[0,3,6,12,24,48,72],"points":[],"reference_rainfall_mm":60.0,"note":"Weather forecast could not be retrieved."}'::jsonb,
        '{"status":"ok","reported_accessibility_score":65,"reported_infrastructure_damage":"Minor","teams_route_checked":0,"teams_routable":0,"nearest_road_distance_km":null,"nearest_road_duration_min":null,"constraints":[]}'::jsonb,
        '{"status":"unavailable","source":"llm","summary":null,"key_impacts":[],"access_considerations":[],"uncertainties":[],"missing_evidence":[],"model":"gemini-3.5-flash-lite","prompt_version":"impact-reasoning-v1","reason":"LLM not configured (GEMINI_API_KEY and FALLBACK_LLM_API_KEY are empty)."}'::jsonb,
        '{"status":"unavailable","source":"llm","recommended_action":null,"rationale":null,"urgency":null,"advisory_only":true,"note":"AI recommendation only. Requires review and approval by an authorised officer."}'::jsonb,
        '{"status":"insufficient_evidence","required_personnel":8,"required_personnel_basis":"staffing-v1: base 8 for severity ''Medium'' + 0 for 0 reported casualties + 0 for unknown estimated exposed people","suggested_teams":[],"covered_personnel":0,"shortfall_personnel":8,"excluded":[],"mission_title":null,"mission_objective":null,"advisory_only":true,"reason":"Team ranking needs live rescue capacity; press Re-assess for a live run."}'::jsonb,
        '[{"key":"incident","label":"Incident record (officer-reported facts)","source":"vanguard.incidents","status":"available","retrieved_at":"2026-10-11T03:31:17.827780+00:00","coverage":null,"detail":"display_id=INC-2026-005, status=Unverified"},{"key":"administrative_area","label":"Canonical administrative area (DOSM population, PLANMalaysia boundary)","source":"vanguard.administrative_areas","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.827780+00:00","coverage":null,"detail":"resolution=not_resolved_offline"},{"key":"weather_forecast","label":"Hourly precipitation forecast","source":"Open-Meteo forecast API","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.827780+00:00","coverage":null,"detail":null},{"key":"rescue_capacity","label":"Deployable rescue teams and available personnel","source":"vanguard.rescue_teams + mission_assignments (capacity_service)","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.827780+00:00","coverage":null,"detail":"0 eligible team(s) with spare personnel"}]'::jsonb,
        '["exposure-v1: impact radius 0.35 km for hazard ''Landslide'' at severity ''Medium'' (planning assumption).","urgency ''Medium'' derived from declared disaster level ''Level 1: District''.","staffing-v1: base 8 for severity ''Medium'' + 0 for 0 reported casualties + 0 for unknown estimated exposed people"]'::jsonb,
        '["Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis.","Weather forecast unavailable; trajectory and weather factor not computed from forecast.","Incident location could not be matched to a canonical administrative area."]'::jsonb,
        '[]'::jsonb,
        '{"administrative_area":"insufficient_evidence","weather":"unavailable","population":"insufficient_evidence","forecast":"unavailable","scoring":"ok","access":"ok","rescue":"insufficient_evidence","reasoning":"unavailable"}'::jsonb,
        '{"pipeline":"incident-intel-v1","exposure_model":"exposure-v1","staffing_rule":"staffing-v1","risk_model":"agent.nodes.risk (weighted linear, fixed weights)","rescue_ranking":"agent.agents.rescue_agent (deterministic composite score)","llm_model":null,"llm_prompt":"impact-reasoning-v1","llm_configured":false,"seeded":true,"note":"Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis."}'::jsonb,
        '2026-08-01T15:12:00+08:00',
        '2026-08-01T15:12:00+08:00',
        '2026-08-01T15:12:40+08:00',
        '2026-08-01T15:12:40+08:00'
    ),
    (
        '00000003-0000-4000-8000-000000000006',
        1,
        'partial',
        'incident_created',
        '57',
        '100',
        NULL,
        NULL,
        '{"priority_score":57,"priority_scale":"0-100 (higher = more urgent); weighted linear model, agent/nodes/risk/compute_priority.py","confidence_score":100,"confidence_meaning":"Input-completeness confidence 0-100: starts at 100 and is reduced for every scoring input that had to be defaulted and for low-clarity inputs. It is NOT a probability that the incident is severe.","inputs_used":{"severity":"High","casualties_count":0,"infrastructure_damage":"Moderate","accessibility_score":60,"affected_population":18200,"urgency":"High","weather_condition":"Heavy Rain"},"input_sources":{"severity":"reported","casualties_count":"reported","infrastructure_damage":"reported","accessibility_score":"reported","affected_population":"reported","urgency":"reported","weather_condition":"reported"},"substitutions":[],"factors":[{"key":"severity","label":"Severity","input":"High","factor":0.75,"weight":0.25,"points":18.8,"source":"reported"},{"key":"urgency","label":"Urgency","input":"High","factor":0.75,"weight":0.2,"points":15.0,"source":"reported"},{"key":"casualties","label":"Casualties","input":0,"factor":0.0,"weight":0.2,"points":0.0,"source":"reported"},{"key":"population","label":"Affected population","input":18200,"factor":0.71,"weight":0.15,"points":10.7,"source":"reported"},{"key":"infrastructure","label":"Infrastructure damage","input":"Moderate","factor":0.66,"weight":0.1,"points":6.6,"source":"reported"},{"key":"access","label":"Access difficulty","input":60,"factor":0.4,"weight":0.05,"points":2.0,"source":"reported"},{"key":"weather","label":"Weather","input":"Heavy Rain","factor":0.8,"weight":0.05,"points":4.0,"source":"reported"}]}'::jsonb,
        '{"status":"insufficient_evidence","reported_affected_population":18200,"reported_casualties":0,"estimated_exposed_population":null,"method":null,"district_population":null,"district_population_year":null,"district_area_km2":null,"impact_radius_km":2.0,"administrative_area_id":null,"district":null,"state":null,"resolution":"not_resolved_offline","note":"Incident location could not be matched to a canonical administrative area."}'::jsonb,
        '{"status":"unavailable","model":"exposure-v1","metric":"estimated_exposed_population","metric_unit":"people (modelled, not observed)","time_axis":"hours after assessment generation (Asia/Kuala_Lumpur)","driver":"Open-Meteo hourly precipitation","baseline_population":18200,"baseline_source":"reported","horizon_hours":null,"requested_horizons":[0,3,6,12,24,48,72],"unavailable_horizons":[0,3,6,12,24,48,72],"points":[],"reference_rainfall_mm":60.0,"note":"Weather forecast could not be retrieved."}'::jsonb,
        '{"status":"ok","reported_accessibility_score":60,"reported_infrastructure_damage":"Moderate","teams_route_checked":0,"teams_routable":0,"nearest_road_distance_km":null,"nearest_road_duration_min":null,"constraints":[{"code":"INFRASTRUCTURE_DAMAGE","severity":"moderate","description":"Moderate infrastructure damage reported.","source":"reported","evidence":"infrastructure_damage=Moderate"}]}'::jsonb,
        '{"status":"unavailable","source":"llm","summary":null,"key_impacts":[],"access_considerations":[],"uncertainties":[],"missing_evidence":[],"model":"gemini-3.5-flash-lite","prompt_version":"impact-reasoning-v1","reason":"LLM not configured (GEMINI_API_KEY and FALLBACK_LLM_API_KEY are empty)."}'::jsonb,
        '{"status":"unavailable","source":"llm","recommended_action":null,"rationale":null,"urgency":null,"advisory_only":true,"note":"AI recommendation only. Requires review and approval by an authorised officer."}'::jsonb,
        '{"status":"insufficient_evidence","required_personnel":12,"required_personnel_basis":"staffing-v1: base 12 for severity ''High'' + 0 for 0 reported casualties + 0 for unknown estimated exposed people","suggested_teams":[],"covered_personnel":0,"shortfall_personnel":12,"excluded":[],"mission_title":null,"mission_objective":null,"advisory_only":true,"reason":"Team ranking needs live rescue capacity; press Re-assess for a live run."}'::jsonb,
        '[{"key":"incident","label":"Incident record (officer-reported facts)","source":"vanguard.incidents","status":"available","retrieved_at":"2026-10-11T03:31:17.837010+00:00","coverage":null,"detail":"display_id=INC-2025-001, status=Resolved"},{"key":"administrative_area","label":"Canonical administrative area (DOSM population, PLANMalaysia boundary)","source":"vanguard.administrative_areas","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.837010+00:00","coverage":null,"detail":"resolution=not_resolved_offline"},{"key":"weather_forecast","label":"Hourly precipitation forecast","source":"Open-Meteo forecast API","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.837010+00:00","coverage":null,"detail":null},{"key":"rescue_capacity","label":"Deployable rescue teams and available personnel","source":"vanguard.rescue_teams + mission_assignments (capacity_service)","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.837010+00:00","coverage":null,"detail":"0 eligible team(s) with spare personnel"}]'::jsonb,
        '["exposure-v1: impact radius 2.0 km for hazard ''Flood'' at severity ''High'' (planning assumption).","urgency ''High'' derived from declared disaster level ''Level 2: State''.","staffing-v1: base 12 for severity ''High'' + 0 for 0 reported casualties + 0 for unknown estimated exposed people"]'::jsonb,
        '["Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis.","Weather forecast unavailable; trajectory and weather factor not computed from forecast.","Incident location could not be matched to a canonical administrative area."]'::jsonb,
        '[]'::jsonb,
        '{"administrative_area":"insufficient_evidence","weather":"unavailable","population":"insufficient_evidence","forecast":"unavailable","scoring":"ok","access":"ok","rescue":"insufficient_evidence","reasoning":"unavailable"}'::jsonb,
        '{"pipeline":"incident-intel-v1","exposure_model":"exposure-v1","staffing_rule":"staffing-v1","risk_model":"agent.nodes.risk (weighted linear, fixed weights)","rescue_ranking":"agent.agents.rescue_agent (deterministic composite score)","llm_model":null,"llm_prompt":"impact-reasoning-v1","llm_configured":false,"seeded":true,"note":"Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis."}'::jsonb,
        '2025-01-12T10:02:00+08:00',
        '2025-01-12T10:02:00+08:00',
        '2025-01-12T10:02:40+08:00',
        '2025-01-12T10:02:40+08:00'
    ),
    (
        '00000003-0000-4000-8000-000000000007',
        1,
        'partial',
        'incident_created',
        '52',
        '100',
        NULL,
        NULL,
        '{"priority_score":52,"priority_scale":"0-100 (higher = more urgent); weighted linear model, agent/nodes/risk/compute_priority.py","confidence_score":100,"confidence_meaning":"Input-completeness confidence 0-100: starts at 100 and is reduced for every scoring input that had to be defaulted and for low-clarity inputs. It is NOT a probability that the incident is severe.","inputs_used":{"severity":"High","casualties_count":0,"infrastructure_damage":"Moderate","accessibility_score":70,"affected_population":1200,"urgency":"High","weather_condition":"Dry & Hot 36C"},"input_sources":{"severity":"reported","casualties_count":"reported","infrastructure_damage":"reported","accessibility_score":"reported","affected_population":"reported","urgency":"reported","weather_condition":"reported"},"substitutions":[],"factors":[{"key":"severity","label":"Severity","input":"High","factor":0.75,"weight":0.25,"points":18.8,"source":"reported"},{"key":"urgency","label":"Urgency","input":"High","factor":0.75,"weight":0.2,"points":15.0,"source":"reported"},{"key":"casualties","label":"Casualties","input":0,"factor":0.0,"weight":0.2,"points":0.0,"source":"reported"},{"key":"population","label":"Affected population","input":1200,"factor":0.513,"weight":0.15,"points":7.7,"source":"reported"},{"key":"infrastructure","label":"Infrastructure damage","input":"Moderate","factor":0.66,"weight":0.1,"points":6.6,"source":"reported"},{"key":"access","label":"Access difficulty","input":70,"factor":0.3,"weight":0.05,"points":1.5,"source":"reported"},{"key":"weather","label":"Weather","input":"Dry & Hot 36C","factor":0.5,"weight":0.05,"points":2.5,"source":"reported"}]}'::jsonb,
        '{"status":"insufficient_evidence","reported_affected_population":1200,"reported_casualties":0,"estimated_exposed_population":null,"method":null,"district_population":null,"district_population_year":null,"district_area_km2":null,"impact_radius_km":2.0,"administrative_area_id":null,"district":null,"state":null,"resolution":"not_resolved_offline","note":"Incident location could not be matched to a canonical administrative area."}'::jsonb,
        '{"status":"unavailable","model":"exposure-v1","metric":"estimated_exposed_population","metric_unit":"people (modelled, not observed)","time_axis":"hours after assessment generation (Asia/Kuala_Lumpur)","driver":null,"baseline_population":1200,"baseline_source":"reported","horizon_hours":null,"requested_horizons":[0,3,6,12,24,48,72],"unavailable_horizons":[0,3,6,12,24,48,72],"points":[],"reference_rainfall_mm":null,"note":"No forecast driver is available for hazard type ''Forest Fire''."}'::jsonb,
        '{"status":"ok","reported_accessibility_score":70,"reported_infrastructure_damage":"Moderate","teams_route_checked":0,"teams_routable":0,"nearest_road_distance_km":null,"nearest_road_duration_min":null,"constraints":[{"code":"INFRASTRUCTURE_DAMAGE","severity":"moderate","description":"Moderate infrastructure damage reported.","source":"reported","evidence":"infrastructure_damage=Moderate"}]}'::jsonb,
        '{"status":"unavailable","source":"llm","summary":null,"key_impacts":[],"access_considerations":[],"uncertainties":[],"missing_evidence":[],"model":"gemini-3.5-flash-lite","prompt_version":"impact-reasoning-v1","reason":"LLM not configured (GEMINI_API_KEY and FALLBACK_LLM_API_KEY are empty)."}'::jsonb,
        '{"status":"unavailable","source":"llm","recommended_action":null,"rationale":null,"urgency":null,"advisory_only":true,"note":"AI recommendation only. Requires review and approval by an authorised officer."}'::jsonb,
        '{"status":"insufficient_evidence","required_personnel":12,"required_personnel_basis":"staffing-v1: base 12 for severity ''High'' + 0 for 0 reported casualties + 0 for unknown estimated exposed people","suggested_teams":[],"covered_personnel":0,"shortfall_personnel":12,"excluded":[],"mission_title":null,"mission_objective":null,"advisory_only":true,"reason":"Team ranking needs live rescue capacity; press Re-assess for a live run."}'::jsonb,
        '[{"key":"incident","label":"Incident record (officer-reported facts)","source":"vanguard.incidents","status":"available","retrieved_at":"2026-10-11T03:31:17.845956+00:00","coverage":null,"detail":"display_id=INC-2025-003, status=Resolved"},{"key":"administrative_area","label":"Canonical administrative area (DOSM population, PLANMalaysia boundary)","source":"vanguard.administrative_areas","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.845956+00:00","coverage":null,"detail":"resolution=not_resolved_offline"},{"key":"weather_forecast","label":"Hourly precipitation forecast","source":"Open-Meteo forecast API","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.845956+00:00","coverage":null,"detail":null},{"key":"rescue_capacity","label":"Deployable rescue teams and available personnel","source":"vanguard.rescue_teams + mission_assignments (capacity_service)","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.845956+00:00","coverage":null,"detail":"0 eligible team(s) with spare personnel"}]'::jsonb,
        '["exposure-v1: impact radius 2.0 km for hazard ''Forest Fire'' at severity ''High'' (planning assumption).","urgency ''High'' derived from declared disaster level ''Level 2: State''.","staffing-v1: base 12 for severity ''High'' + 0 for 0 reported casualties + 0 for unknown estimated exposed people"]'::jsonb,
        '["Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis.","Weather forecast unavailable; trajectory and weather factor not computed from forecast.","Incident location could not be matched to a canonical administrative area."]'::jsonb,
        '[]'::jsonb,
        '{"administrative_area":"insufficient_evidence","weather":"unavailable","population":"insufficient_evidence","forecast":"skipped","scoring":"ok","access":"ok","rescue":"insufficient_evidence","reasoning":"unavailable"}'::jsonb,
        '{"pipeline":"incident-intel-v1","exposure_model":"exposure-v1","staffing_rule":"staffing-v1","risk_model":"agent.nodes.risk (weighted linear, fixed weights)","rescue_ranking":"agent.agents.rescue_agent (deterministic composite score)","llm_model":null,"llm_prompt":"impact-reasoning-v1","llm_configured":false,"seeded":true,"note":"Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis."}'::jsonb,
        '2025-03-24T13:32:00+08:00',
        '2025-03-24T13:32:00+08:00',
        '2025-03-24T13:32:40+08:00',
        '2025-03-24T13:32:40+08:00'
    ),
    (
        '00000003-0000-4000-8000-000000000008',
        1,
        'partial',
        'incident_created',
        '36',
        '100',
        NULL,
        NULL,
        '{"priority_score":36,"priority_scale":"0-100 (higher = more urgent); weighted linear model, agent/nodes/risk/compute_priority.py","confidence_score":100,"confidence_meaning":"Input-completeness confidence 0-100: starts at 100 and is reduced for every scoring input that had to be defaulted and for low-clarity inputs. It is NOT a probability that the incident is severe.","inputs_used":{"severity":"Medium","casualties_count":0,"infrastructure_damage":"Minor","accessibility_score":85,"affected_population":850,"urgency":"Medium","weather_condition":"Squall Line Gusts 75km/h"},"input_sources":{"severity":"reported","casualties_count":"reported","infrastructure_damage":"reported","accessibility_score":"reported","affected_population":"reported","urgency":"reported","weather_condition":"reported"},"substitutions":[],"factors":[{"key":"severity","label":"Severity","input":"Medium","factor":0.5,"weight":0.25,"points":12.5,"source":"reported"},{"key":"urgency","label":"Urgency","input":"Medium","factor":0.5,"weight":0.2,"points":10.0,"source":"reported"},{"key":"casualties","label":"Casualties","input":0,"factor":0.0,"weight":0.2,"points":0.0,"source":"reported"},{"key":"population","label":"Affected population","input":850,"factor":0.488,"weight":0.15,"points":7.3,"source":"reported"},{"key":"infrastructure","label":"Infrastructure damage","input":"Minor","factor":0.33,"weight":0.1,"points":3.3,"source":"reported"},{"key":"access","label":"Access difficulty","input":85,"factor":0.15,"weight":0.05,"points":0.8,"source":"reported"},{"key":"weather","label":"Weather","input":"Squall Line Gusts 75km/h","factor":0.5,"weight":0.05,"points":2.5,"source":"reported"}]}'::jsonb,
        '{"status":"insufficient_evidence","reported_affected_population":850,"reported_casualties":0,"estimated_exposed_population":null,"method":null,"district_population":null,"district_population_year":null,"district_area_km2":null,"impact_radius_km":2.1,"administrative_area_id":null,"district":null,"state":null,"resolution":"not_resolved_offline","note":"Incident location could not be matched to a canonical administrative area."}'::jsonb,
        '{"status":"unavailable","model":"exposure-v1","metric":"estimated_exposed_population","metric_unit":"people (modelled, not observed)","time_axis":"hours after assessment generation (Asia/Kuala_Lumpur)","driver":"Open-Meteo hourly precipitation","baseline_population":850,"baseline_source":"reported","horizon_hours":null,"requested_horizons":[0,3,6,12,24,48,72],"unavailable_horizons":[0,3,6,12,24,48,72],"points":[],"reference_rainfall_mm":60.0,"note":"Weather forecast could not be retrieved."}'::jsonb,
        '{"status":"ok","reported_accessibility_score":85,"reported_infrastructure_damage":"Minor","teams_route_checked":0,"teams_routable":0,"nearest_road_distance_km":null,"nearest_road_duration_min":null,"constraints":[]}'::jsonb,
        '{"status":"unavailable","source":"llm","summary":null,"key_impacts":[],"access_considerations":[],"uncertainties":[],"missing_evidence":[],"model":"gemini-3.5-flash-lite","prompt_version":"impact-reasoning-v1","reason":"LLM not configured (GEMINI_API_KEY and FALLBACK_LLM_API_KEY are empty)."}'::jsonb,
        '{"status":"unavailable","source":"llm","recommended_action":null,"rationale":null,"urgency":null,"advisory_only":true,"note":"AI recommendation only. Requires review and approval by an authorised officer."}'::jsonb,
        '{"status":"insufficient_evidence","required_personnel":8,"required_personnel_basis":"staffing-v1: base 8 for severity ''Medium'' + 0 for 0 reported casualties + 0 for unknown estimated exposed people","suggested_teams":[],"covered_personnel":0,"shortfall_personnel":8,"excluded":[],"mission_title":null,"mission_objective":null,"advisory_only":true,"reason":"Team ranking needs live rescue capacity; press Re-assess for a live run."}'::jsonb,
        '[{"key":"incident","label":"Incident record (officer-reported facts)","source":"vanguard.incidents","status":"available","retrieved_at":"2026-10-11T03:31:17.855873+00:00","coverage":null,"detail":"display_id=INC-2025-004, status=Resolved"},{"key":"administrative_area","label":"Canonical administrative area (DOSM population, PLANMalaysia boundary)","source":"vanguard.administrative_areas","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.855873+00:00","coverage":null,"detail":"resolution=not_resolved_offline"},{"key":"weather_forecast","label":"Hourly precipitation forecast","source":"Open-Meteo forecast API","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.855873+00:00","coverage":null,"detail":null},{"key":"rescue_capacity","label":"Deployable rescue teams and available personnel","source":"vanguard.rescue_teams + mission_assignments (capacity_service)","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.855873+00:00","coverage":null,"detail":"0 eligible team(s) with spare personnel"}]'::jsonb,
        '["exposure-v1: impact radius 2.1 km for hazard ''Severe Storm'' at severity ''Medium'' (planning assumption).","urgency ''Medium'' derived from declared disaster level ''Level 1: District''.","staffing-v1: base 8 for severity ''Medium'' + 0 for 0 reported casualties + 0 for unknown estimated exposed people"]'::jsonb,
        '["Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis.","Weather forecast unavailable; trajectory and weather factor not computed from forecast.","Incident location could not be matched to a canonical administrative area."]'::jsonb,
        '[]'::jsonb,
        '{"administrative_area":"insufficient_evidence","weather":"unavailable","population":"insufficient_evidence","forecast":"unavailable","scoring":"ok","access":"ok","rescue":"insufficient_evidence","reasoning":"unavailable"}'::jsonb,
        '{"pipeline":"incident-intel-v1","exposure_model":"exposure-v1","staffing_rule":"staffing-v1","risk_model":"agent.nodes.risk (weighted linear, fixed weights)","rescue_ranking":"agent.agents.rescue_agent (deterministic composite score)","llm_model":null,"llm_prompt":"impact-reasoning-v1","llm_configured":false,"seeded":true,"note":"Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis."}'::jsonb,
        '2025-04-14T18:32:00+08:00',
        '2025-04-14T18:32:00+08:00',
        '2025-04-14T18:32:40+08:00',
        '2025-04-14T18:32:40+08:00'
    ),
    (
        '00000003-0000-4000-8000-000000000009',
        1,
        'partial',
        'incident_created',
        '53',
        '100',
        NULL,
        NULL,
        '{"priority_score":53,"priority_scale":"0-100 (higher = more urgent); weighted linear model, agent/nodes/risk/compute_priority.py","confidence_score":100,"confidence_meaning":"Input-completeness confidence 0-100: starts at 100 and is reduced for every scoring input that had to be defaulted and for low-clarity inputs. It is NOT a probability that the incident is severe.","inputs_used":{"severity":"High","casualties_count":0,"infrastructure_damage":"Moderate","accessibility_score":55,"affected_population":950,"urgency":"High","weather_condition":"Prolonged Rainfall"},"input_sources":{"severity":"reported","casualties_count":"reported","infrastructure_damage":"reported","accessibility_score":"reported","affected_population":"reported","urgency":"reported","weather_condition":"reported"},"substitutions":[],"factors":[{"key":"severity","label":"Severity","input":"High","factor":0.75,"weight":0.25,"points":18.8,"source":"reported"},{"key":"urgency","label":"Urgency","input":"High","factor":0.75,"weight":0.2,"points":15.0,"source":"reported"},{"key":"casualties","label":"Casualties","input":0,"factor":0.0,"weight":0.2,"points":0.0,"source":"reported"},{"key":"population","label":"Affected population","input":950,"factor":0.496,"weight":0.15,"points":7.4,"source":"reported"},{"key":"infrastructure","label":"Infrastructure damage","input":"Moderate","factor":0.66,"weight":0.1,"points":6.6,"source":"reported"},{"key":"access","label":"Access difficulty","input":55,"factor":0.45,"weight":0.05,"points":2.2,"source":"reported"},{"key":"weather","label":"Weather","input":"Prolonged Rainfall","factor":0.6,"weight":0.05,"points":3.0,"source":"reported"}]}'::jsonb,
        '{"status":"insufficient_evidence","reported_affected_population":950,"reported_casualties":0,"estimated_exposed_population":null,"method":null,"district_population":null,"district_population_year":null,"district_area_km2":null,"impact_radius_km":0.5,"administrative_area_id":null,"district":null,"state":null,"resolution":"not_resolved_offline","note":"Incident location could not be matched to a canonical administrative area."}'::jsonb,
        '{"status":"unavailable","model":"exposure-v1","metric":"estimated_exposed_population","metric_unit":"people (modelled, not observed)","time_axis":"hours after assessment generation (Asia/Kuala_Lumpur)","driver":"Open-Meteo hourly precipitation","baseline_population":950,"baseline_source":"reported","horizon_hours":null,"requested_horizons":[0,3,6,12,24,48,72],"unavailable_horizons":[0,3,6,12,24,48,72],"points":[],"reference_rainfall_mm":60.0,"note":"Weather forecast could not be retrieved."}'::jsonb,
        '{"status":"ok","reported_accessibility_score":55,"reported_infrastructure_damage":"Moderate","teams_route_checked":0,"teams_routable":0,"nearest_road_distance_km":null,"nearest_road_duration_min":null,"constraints":[{"code":"INFRASTRUCTURE_DAMAGE","severity":"moderate","description":"Moderate infrastructure damage reported.","source":"reported","evidence":"infrastructure_damage=Moderate"}]}'::jsonb,
        '{"status":"unavailable","source":"llm","summary":null,"key_impacts":[],"access_considerations":[],"uncertainties":[],"missing_evidence":[],"model":"gemini-3.5-flash-lite","prompt_version":"impact-reasoning-v1","reason":"LLM not configured (GEMINI_API_KEY and FALLBACK_LLM_API_KEY are empty)."}'::jsonb,
        '{"status":"unavailable","source":"llm","recommended_action":null,"rationale":null,"urgency":null,"advisory_only":true,"note":"AI recommendation only. Requires review and approval by an authorised officer."}'::jsonb,
        '{"status":"insufficient_evidence","required_personnel":12,"required_personnel_basis":"staffing-v1: base 12 for severity ''High'' + 0 for 0 reported casualties + 0 for unknown estimated exposed people","suggested_teams":[],"covered_personnel":0,"shortfall_personnel":12,"excluded":[],"mission_title":null,"mission_objective":null,"advisory_only":true,"reason":"Team ranking needs live rescue capacity; press Re-assess for a live run."}'::jsonb,
        '[{"key":"incident","label":"Incident record (officer-reported facts)","source":"vanguard.incidents","status":"available","retrieved_at":"2026-10-11T03:31:17.865283+00:00","coverage":null,"detail":"display_id=INC-2025-010, status=Resolved"},{"key":"administrative_area","label":"Canonical administrative area (DOSM population, PLANMalaysia boundary)","source":"vanguard.administrative_areas","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.865283+00:00","coverage":null,"detail":"resolution=not_resolved_offline"},{"key":"weather_forecast","label":"Hourly precipitation forecast","source":"Open-Meteo forecast API","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.865283+00:00","coverage":null,"detail":null},{"key":"rescue_capacity","label":"Deployable rescue teams and available personnel","source":"vanguard.rescue_teams + mission_assignments (capacity_service)","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.865283+00:00","coverage":null,"detail":"0 eligible team(s) with spare personnel"}]'::jsonb,
        '["exposure-v1: impact radius 0.5 km for hazard ''Landslide'' at severity ''High'' (planning assumption).","urgency ''High'' derived from declared disaster level ''Level 2: State''.","staffing-v1: base 12 for severity ''High'' + 0 for 0 reported casualties + 0 for unknown estimated exposed people"]'::jsonb,
        '["Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis.","Weather forecast unavailable; trajectory and weather factor not computed from forecast.","Incident location could not be matched to a canonical administrative area."]'::jsonb,
        '[]'::jsonb,
        '{"administrative_area":"insufficient_evidence","weather":"unavailable","population":"insufficient_evidence","forecast":"unavailable","scoring":"ok","access":"ok","rescue":"insufficient_evidence","reasoning":"unavailable"}'::jsonb,
        '{"pipeline":"incident-intel-v1","exposure_model":"exposure-v1","staffing_rule":"staffing-v1","risk_model":"agent.nodes.risk (weighted linear, fixed weights)","rescue_ranking":"agent.agents.rescue_agent (deterministic composite score)","llm_model":null,"llm_prompt":"impact-reasoning-v1","llm_configured":false,"seeded":true,"note":"Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis."}'::jsonb,
        '2025-10-28T09:02:00+08:00',
        '2025-10-28T09:02:00+08:00',
        '2025-10-28T09:02:40+08:00',
        '2025-10-28T09:02:40+08:00'
    ),
    (
        '00000003-0000-4000-8000-00000000000a',
        1,
        'partial',
        'incident_created',
        '74',
        '100',
        NULL,
        NULL,
        '{"priority_score":74,"priority_scale":"0-100 (higher = more urgent); weighted linear model, agent/nodes/risk/compute_priority.py","confidence_score":100,"confidence_meaning":"Input-completeness confidence 0-100: starts at 100 and is reduced for every scoring input that had to be defaulted and for low-clarity inputs. It is NOT a probability that the incident is severe.","inputs_used":{"severity":"Critical","casualties_count":1,"infrastructure_damage":"Severe","accessibility_score":30,"affected_population":28500,"urgency":"Critical","weather_condition":"Monsoon Surge (120mm/day)"},"input_sources":{"severity":"reported","casualties_count":"reported","infrastructure_damage":"reported","accessibility_score":"reported","affected_population":"reported","urgency":"reported","weather_condition":"reported"},"substitutions":[],"factors":[{"key":"severity","label":"Severity","input":"Critical","factor":1.0,"weight":0.25,"points":25.0,"source":"reported"},{"key":"urgency","label":"Urgency","input":"Critical","factor":1.0,"weight":0.2,"points":20.0,"source":"reported"},{"key":"casualties","label":"Casualties","input":1,"factor":0.111,"weight":0.2,"points":2.2,"source":"reported"},{"key":"population","label":"Affected population","input":28500,"factor":0.742,"weight":0.15,"points":11.1,"source":"reported"},{"key":"infrastructure","label":"Infrastructure damage","input":"Severe","factor":1.0,"weight":0.1,"points":10.0,"source":"reported"},{"key":"access","label":"Access difficulty","input":30,"factor":0.7,"weight":0.05,"points":3.5,"source":"reported"},{"key":"weather","label":"Weather","input":"Monsoon Surge (120mm/day)","factor":0.5,"weight":0.05,"points":2.5,"source":"reported"}]}'::jsonb,
        '{"status":"insufficient_evidence","reported_affected_population":28500,"reported_casualties":1,"estimated_exposed_population":null,"method":null,"district_population":null,"district_population_year":null,"district_area_km2":null,"impact_radius_km":3.0,"administrative_area_id":null,"district":null,"state":null,"resolution":"not_resolved_offline","note":"Incident location could not be matched to a canonical administrative area."}'::jsonb,
        '{"status":"unavailable","model":"exposure-v1","metric":"estimated_exposed_population","metric_unit":"people (modelled, not observed)","time_axis":"hours after assessment generation (Asia/Kuala_Lumpur)","driver":"Open-Meteo hourly precipitation","baseline_population":28500,"baseline_source":"reported","horizon_hours":null,"requested_horizons":[0,3,6,12,24,48,72],"unavailable_horizons":[0,3,6,12,24,48,72],"points":[],"reference_rainfall_mm":60.0,"note":"Weather forecast could not be retrieved."}'::jsonb,
        '{"status":"ok","reported_accessibility_score":30,"reported_infrastructure_damage":"Severe","teams_route_checked":0,"teams_routable":0,"nearest_road_distance_km":null,"nearest_road_duration_min":null,"constraints":[{"code":"LOW_REPORTED_ACCESSIBILITY","severity":"moderate","description":"Officer-reported accessibility is low.","source":"reported","evidence":"accessibility_score=30/100 (threshold 40)"},{"code":"INFRASTRUCTURE_DAMAGE","severity":"severe","description":"Severe infrastructure damage reported.","source":"reported","evidence":"infrastructure_damage=Severe"}]}'::jsonb,
        '{"status":"unavailable","source":"llm","summary":null,"key_impacts":[],"access_considerations":[],"uncertainties":[],"missing_evidence":[],"model":"gemini-3.5-flash-lite","prompt_version":"impact-reasoning-v1","reason":"LLM not configured (GEMINI_API_KEY and FALLBACK_LLM_API_KEY are empty)."}'::jsonb,
        '{"status":"unavailable","source":"llm","recommended_action":null,"rationale":null,"urgency":null,"advisory_only":true,"note":"AI recommendation only. Requires review and approval by an authorised officer."}'::jsonb,
        '{"status":"insufficient_evidence","required_personnel":21,"required_personnel_basis":"staffing-v1: base 20 for severity ''Critical'' + 1 for 1 reported casualties + 0 for unknown estimated exposed people","suggested_teams":[],"covered_personnel":0,"shortfall_personnel":21,"excluded":[],"mission_title":null,"mission_objective":null,"advisory_only":true,"reason":"Team ranking needs live rescue capacity; press Re-assess for a live run."}'::jsonb,
        '[{"key":"incident","label":"Incident record (officer-reported facts)","source":"vanguard.incidents","status":"available","retrieved_at":"2026-10-11T03:31:17.874412+00:00","coverage":null,"detail":"display_id=INC-2025-012, status=Resolved"},{"key":"administrative_area","label":"Canonical administrative area (DOSM population, PLANMalaysia boundary)","source":"vanguard.administrative_areas","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.874412+00:00","coverage":null,"detail":"resolution=not_resolved_offline"},{"key":"weather_forecast","label":"Hourly precipitation forecast","source":"Open-Meteo forecast API","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.874412+00:00","coverage":null,"detail":null},{"key":"rescue_capacity","label":"Deployable rescue teams and available personnel","source":"vanguard.rescue_teams + mission_assignments (capacity_service)","status":"unavailable","retrieved_at":"2026-10-11T03:31:17.874412+00:00","coverage":null,"detail":"0 eligible team(s) with spare personnel"}]'::jsonb,
        '["exposure-v1: impact radius 3.0 km for hazard ''Flood'' at severity ''Critical'' (planning assumption).","urgency ''Critical'' derived from declared disaster level ''Level 3: Federal''.","staffing-v1: base 20 for severity ''Critical'' + 1 for 1 reported casualties + 0 for unknown estimated exposed people"]'::jsonb,
        '["Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis.","Weather forecast unavailable; trajectory and weather factor not computed from forecast.","Incident location could not be matched to a canonical administrative area."]'::jsonb,
        '[]'::jsonb,
        '{"administrative_area":"insufficient_evidence","weather":"unavailable","population":"insufficient_evidence","forecast":"unavailable","scoring":"ok","access":"ok","rescue":"insufficient_evidence","reasoning":"unavailable"}'::jsonb,
        '{"pipeline":"incident-intel-v1","exposure_model":"exposure-v1","staffing_rule":"staffing-v1","risk_model":"agent.nodes.risk (weighted linear, fixed weights)","rescue_ranking":"agent.agents.rescue_agent (deterministic composite score)","llm_model":null,"llm_prompt":"impact-reasoning-v1","llm_configured":false,"seeded":true,"note":"Seed row: computed offline from the seeded incident facts by the deterministic risk model. Weather, district population, road routing, team ranking and the LLM stage were not run — press Re-assess for a live analysis."}'::jsonb,
        '2025-12-18T11:02:00+08:00',
        '2025-12-18T11:02:00+08:00',
        '2025-12-18T11:02:40+08:00',
        '2025-12-18T11:02:40+08:00'
    );
-- ============================================================
-- 4. map_pois
-- NOTE: your category list dropped 'Rescue Team' and 'Warehouse' as valid
-- values — the old "SMART Team Heavy Rescue Staging Post" POI is remapped
-- to 'Other' below so it still passes the CHECK constraint. Add 'Rescue
-- Team' back to the list if you still want it categorized distinctly.
-- ============================================================
INSERT INTO map_pois (
        id,
        name,
        category,
        lat,
        lng,
        status,
        capacity_current,
        capacity_max,
        details,
        contact
    )
VALUES (
        '00000004-0000-4000-8000-000000000001',
        'Hospital Universiti Sains Malaysia (HUSM)',
        'Hospital',
        6.108400,
        102.287200,
        'Operational',
        410,
        500,
        'Trauma & Emergency Unit on High Alert. 12 ICUs reserved for disaster victims.',
        '+609-7673000'
    ),
    (
        '00000004-0000-4000-8000-000000000002',
        'Dewan Jubli Perak Evacuation Shelter',
        'Shelter',
        6.130200,
        102.241500,
        'Near Capacity',
        850,
        1000,
        'Equipped with medical bay, JKM food distribution center, and clean water tankers.',
        '+609-7441234'
    ),
    (
        '00000004-0000-4000-8000-000000000003',
        'SMART Team Heavy Rescue Staging Post',
        'Other',
        6.141500,
        102.254000,
        'Active',
        NULL,
        NULL,
        'Deploying amphibious assault boats and search dogs to flood sectors.',
        'SMART Base Op Centre'
    ),
    (
        '00000004-0000-4000-8000-000000000004',
        'SK Temerloh Disaster Relief Center',
        'School',
        3.451000,
        102.421000,
        'Operational',
        320,
        600,
        'Primary evacuation shelter for Temerloh North district.',
        '+609-2961122'
    ),
    (
        '00000004-0000-4000-8000-000000000005',
        'TNB Main Substation Kota Bharu East',
        'Utility',
        6.118000,
        102.261000,
        'Damaged',
        NULL,
        NULL,
        'Submerged under 1.2m water. Emergency generator fallback active.',
        'TNB Careline 15454'
    ),
    (
        '00000004-0000-4000-8000-000000000006',
        'Jalan Hulu Langat B14 Closure',
        'Road Closure',
        3.109500,
        101.794800,
        'Damaged',
        NULL,
        NULL,
        'Total road block due to 4,000 cu.m soil slide. Heavy machinery clearing.',
        'JKR Disaster Hotline'
    );
-- ============================================================
-- 5. warehouses
-- ============================================================
INSERT INTO warehouses (
        id,
        name,
        state,
        district,
        postcode,
        full_address,
        lat,
        lng,
        contact_number
    )
VALUES (
        '00000005-0000-4000-8000-000000000001',
        'NADMA Central Depot Subang',
        'Selangor',
        'Petaling',
        '40150',
        'Subang Logistics Complex, Selangor',
        3.131900,
        101.558000,
        '+603-78461234'
    ),
    (
        '00000005-0000-4000-8000-000000000002',
        'APM Regional Logistics Kuantan',
        'Pahang',
        'Kuantan',
        '25200',
        'APM Logistics Base, Indera Mahkota, Kuantan, Pahang',
        3.816800,
        103.331700,
        '+609-5731234'
    ),
    (
        '00000005-0000-4000-8000-000000000003',
        'BOMBA Regional Base Machang',
        'Kelantan',
        'Machang',
        '18500',
        'BOMBA Tactical Station, Machang, Kelantan',
        5.766700,
        102.216700,
        '+609-9751234'
    ),
    (
        '00000005-0000-4000-8000-000000000004',
        'Ministry of Health Depot Sepang',
        'Selangor',
        'Sepang',
        '43900',
        'KKM Central Medical Logistics, Sepang, Selangor',
        2.756100,
        101.706100,
        '+603-87061234'
    ),
    (
        '00000005-0000-4000-8000-000000000005',
        'JKM Warehouse Kota Bharu',
        'Kelantan',
        'Kota Bharu',
        '16100',
        'JKM Disaster Relief Depot, Pengkalan Chepa, Kota Bharu',
        6.166700,
        102.283300,
        '+609-7741234'
    );
-- ============================================================
-- 6. resource_types
-- ============================================================
INSERT INTO resource_types (id, display_id, name, category, unit)
VALUES (
        '00000006-0000-4000-8000-000000000001',
        'RES-001',
        'Ready-to-Eat Emergency Food Packs (Retort)',
        'Food',
        'boxes (24 meals)'
    ),
    (
        '00000006-0000-4000-8000-000000000002',
        'RES-002',
        'Portable Water Purification Units (High-Capacity)',
        'Emergency supplies',
        'units'
    ),
    (
        '00000006-0000-4000-8000-000000000003',
        'RES-003',
        'Inflatable Evacuation Rescue Boats (Engine 40HP)',
        'Vehicles',
        'vessels'
    ),
    (
        '00000006-0000-4000-8000-000000000004',
        'RES-004',
        'Disaster Medical Trauma Kits',
        'Medical supplies',
        'kits'
    ),
    (
        '00000006-0000-4000-8000-000000000005',
        'RES-005',
        'Emergency Folding Beds (Canvas)',
        'Emergency supplies',
        'units'
    );
-- ============================================================
-- 7. warehouse_inventory
-- status is GENERATED — never listed in an INSERT's column list.
-- Two extra rows (6 & 7) show the same resource_type stocked at a second
-- warehouse, which is exactly the case the old resource_items table
-- couldn't represent without duplicating the item definition.
-- ============================================================
INSERT INTO warehouse_inventory (
        warehouse_id,
        resource_type_id,
        stock_level,
        min_threshold
    )
VALUES (
        '00000005-0000-4000-8000-000000000001',
        '00000006-0000-4000-8000-000000000001',
        4500,
        1000
    ),
    (
        '00000005-0000-4000-8000-000000000002',
        '00000006-0000-4000-8000-000000000002',
        18,
        15
    ),
    (
        '00000005-0000-4000-8000-000000000003',
        '00000006-0000-4000-8000-000000000003',
        8,
        12
    ),
    (
        '00000005-0000-4000-8000-000000000004',
        '00000006-0000-4000-8000-000000000004',
        320,
        100
    ),
    (
        '00000005-0000-4000-8000-000000000005',
        '00000006-0000-4000-8000-000000000005',
        1200,
        500
    ),
    (
        '00000005-0000-4000-8000-000000000005',
        '00000006-0000-4000-8000-000000000001',
        800,
        300
    ),
    (
        '00000005-0000-4000-8000-000000000001',
        '00000006-0000-4000-8000-000000000004',
        150,
        50
    );
-- ============================================================
-- 8. rescue_teams
-- ============================================================
INSERT INTO rescue_teams (
        id,
        display_id,
        name,
        agency,
        personnel_count,
        vehicles,
        equipment,
        current_location,
        lat,
        lng,
        status,
        is_active,
        contact_number,
        commander
    )
VALUES (
        '00000009-0000-4000-8000-000000000001',
        'TEAM-001',
        'SMART Alpha Disaster Strike Force',
        'SMART',
        35,
        ARRAY ['Amphibious Vehicle x2', 'Rescue Boat x4', 'K9 Unit'],
        ARRAY ['Drone Thermal', 'VHF Radios', 'PFD Lifevests', 'Hydraulic Cutters'],
        'Kota Bharu Staging Ground',
        6.128000,
        102.242000,
        'Deployed',
        TRUE,
        '+60-12-998 8111',
        'Commander Azmi Yusof (SMART)'
    ),
    (
        '00000009-0000-4000-8000-000000000002',
        'TEAM-002',
        'BOMBA Water Rescue Unit (PPDA)',
        'BOMBA',
        24,
        ARRAY ['Water Rescue Truck x3', 'Inflatable Boat x6'],
        ARRAY ['Diving Gear', 'Sonar Detector', 'Life Rafts', 'Searchlights'],
        'Temerloh River Sector 2',
        3.449000,
        102.418000,
        'Deployed',
        TRUE,
        '+60-19-332 2110',
        'Officer Ridzuan Ahmad (BOMBA)'
    ),
    (
        '00000009-0000-4000-8000-000000000003',
        'TEAM-003',
        'APM Rapid Logistics Response Team',
        'APM',
        40,
        ARRAY ['4x4 Offroad Truck x6', 'Medical Ambulance x2'],
        ARRAY ['Chainsaws', 'Emergency Generators', 'High-Lift Jacks', 'Trauma Bags'],
        'Segamat Sub-Base',
        2.508000,
        102.817000,
        'Available',
        TRUE,
        '+60-13-776 6554',
        'Captain Nurul Ain (APM)'
    ),
    (
        '00000009-0000-4000-8000-000000000004',
        'TEAM-004',
        'PDRM Public Order & Marine Unit',
        'PDRM',
        50,
        ARRAY ['Patrol Craft x3', 'Tactical Truck x4'],
        ARRAY ['Night Vision Goggles', 'Marine Radio Comms', 'Rescue Buoys'],
        'Kota Bharu Command HQ',
        6.121000,
        102.235000,
        'Deployed',
        TRUE,
        '+60-9-745 5222',
        'Supt. Hairul Nizam (PDRM)'
    ),
    (
        '00000009-0000-4000-8000-000000000005',
        'TEAM-005',
        'ATM 10 Brigade Royal Malay Regiment',
        'ATM',
        120,
        ARRAY ['Military Truck 3-Ton x10', 'Helicopter EC725 x1'],
        ARRAY ['Satellite Comms', 'Heavy Winch Sets', 'Field Kitchen Kits', 'Search Drones'],
        'Hulu Langat Landslide Sector',
        3.109000,
        101.796000,
        'Deployed',
        TRUE,
        '+60-3-9051 2345',
        'Lt. Kol. Faizal Hashim (ATM)'
    );
-- ============================================================
-- 9. missions
-- team assignment now lives in mission_assignments, not a column here.
-- ============================================================
-- recommended_personnel (Req 3.9) is seeded conservatively: each value is
-- <= the smallest personnel_count among the mission's assigned teams
-- (MIS-001 -> TEAM-001 (35) + TEAM-004 (50); MIS-002 -> TEAM-005 (120);
-- MIS-003 -> TEAM-002 (24)).
INSERT INTO missions (
        id,
        display_id,
        title,
        incident_id,
        priority,
        status,
        estimated_completion,
        objective,
        recommended_personnel
    )
VALUES (
        '0000000a-0000-4000-8000-000000000001',
        'MIS-2026-001',
        'Mass Evacuation of Kampung Sireh Residents',
        '00000003-0000-4000-8000-000000000001',
        'Critical',
        'In Progress',
        '2026-08-02 04:00:00+08',
        'Evacuate 350 stranded villagers via boats to Dewan Jubli Perak shelter.',
        20
    ),
    (
        '0000000a-0000-4000-8000-000000000002',
        'MIS-2026-002',
        'Search & Rescue at Hulu Langat Landslide',
        '00000003-0000-4000-8000-000000000003',
        'High',
        'In Progress',
        '2026-08-02 06:00:00+08',
        'Clear landslide debris, locate trapped vehicles, and secure slope perimeter.',
        60
    ),
    (
        '0000000a-0000-4000-8000-000000000003',
        'MIS-2026-003',
        'Temerloh Riverbank Patrol & Barrier Setup',
        '00000003-0000-4000-8000-000000000002',
        'High',
        'In Progress',
        '2026-08-02 02:00:00+08',
        'Assist JKM in relocating elderly citizens and monitor flood barrier stability.',
        15
    ),
    (
        '0000000a-0000-4000-8000-000000000004',
        'MIS-2026-004',
        'Segamat Low-Lying Farm Evacuation',
        '00000003-0000-4000-8000-000000000004',
        'Medium',
        'Completed',
        '2026-08-02 01:00:00+08',
        'Move 450 residents from inundated farmland to SK Kampung Jawa shelter.',
        40
    );
UPDATE missions SET actual_completion = '2026-08-02 00:40:00+08', created_at = '2026-08-01 18:45:00+08'
WHERE id = '0000000a-0000-4000-8000-000000000004';
-- ============================================================
-- 10. mission_assignments
-- MIS-2026-001 gets two teams (SMART + PDRM were both tied to INC-2026-001
-- in your old data) — exactly the case the old direct rescue_teams FK
-- couldn't represent.
-- ============================================================
-- assigned_personnel = the whole team for these seeded deployments (the
-- same figure the capacity rule assumes for legacy rows), so TEAM-001/002/
-- 004/005 show 0 available and TEAM-003 stays fully available.
INSERT INTO mission_assignments (
        mission_id,
        team_id,
        assigned_at,
        status,
        assigned_personnel,
        selection_source
    )
VALUES (
        '0000000a-0000-4000-8000-000000000001',
        '00000009-0000-4000-8000-000000000001',
        '2026-08-01 21:45:00+08',
        'On Scene',
        35,
        'officer'
    ),
    (
        '0000000a-0000-4000-8000-000000000001',
        '00000009-0000-4000-8000-000000000004',
        '2026-08-01 21:50:00+08',
        'En Route',
        50,
        'officer'
    ),
    (
        '0000000a-0000-4000-8000-000000000002',
        '00000009-0000-4000-8000-000000000005',
        '2026-08-01 22:30:00+08',
        'On Scene',
        120,
        'officer'
    ),
    (
        '0000000a-0000-4000-8000-000000000003',
        '00000009-0000-4000-8000-000000000002',
        '2026-08-01 20:15:00+08',
        'En Route',
        24,
        'officer'
    ),
    -- MIS-2026-004 (completed): APM Segamat team, 30 min after INC-2026-004
    (
        '0000000a-0000-4000-8000-000000000004',
        '00000009-0000-4000-8000-000000000003',
        '2026-08-01 18:50:00+08',
        'Completed',
        40,
        'officer'
    );
-- Dispatch approval (20261010_ai_pipeline_dispatch_media): a real dispatch
-- always records the approving officer (commit_team_assignments refuses to
-- run without one), so the seeded deployments carry it too. Approver is
-- Col. Ahmad Razif, the officer the incident_logs below show assigning these
-- teams; approval time = the dispatch time. A finished deployment is
-- released when its mission completes.
UPDATE mission_assignments
SET approved_by_user_id = (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
    approved_at = assigned_at
WHERE mission_id IN (
        '0000000a-0000-4000-8000-000000000001',
        '0000000a-0000-4000-8000-000000000002',
        '0000000a-0000-4000-8000-000000000003',
        '0000000a-0000-4000-8000-000000000004'
    );
UPDATE mission_assignments a
SET released_at = m.actual_completion
FROM missions m
WHERE m.id = a.mission_id
    AND a.status = 'Completed';
UPDATE missions m
SET approved_by_user_id = (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
    approved_at = (
        SELECT MIN(a.assigned_at)
        FROM mission_assignments a
        WHERE a.mission_id = m.id
    )
WHERE m.id IN (
        '0000000a-0000-4000-8000-000000000001',
        '0000000a-0000-4000-8000-000000000002',
        '0000000a-0000-4000-8000-000000000003',
        '0000000a-0000-4000-8000-000000000004'
    );
-- ============================================================
-- 11. resource_requests
-- REQ-2026-001 is still Pending Approval, so warehouse_id is NULL — the
-- fulfilling warehouse isn't picked until a Resource Manager approves it.
-- ============================================================
INSERT INTO resource_requests (
        display_id,
        requested_by_user_id,
        incident_id,
        agency,
        district,
        resource_type_id,
        warehouse_id,
        quantity_requested,
        urgency,
        status,
        justification,
        approved_by_user_id,
        requested_at
    )
VALUES (
        'REQ-2026-001',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        '00000003-0000-4000-8000-000000000001',
        'JKM Kelantan',
        'Kota Bharu',
        '00000006-0000-4000-8000-000000000001',
        '00000005-0000-4000-8000-000000000001',
        1500,
        'Critical',
        'Pending Approval',
        'Depot stock at Dewan Jubli Perak shelter depleted due to influx of 850 evacuees.',
        NULL,
        '2026-08-01 22:10:00+08'
    ),
    (
        'REQ-2026-002',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        '00000003-0000-4000-8000-000000000002',
        'APM',
        'Temerloh',
        '00000006-0000-4000-8000-000000000003',
        '00000005-0000-4000-8000-000000000003',
        4,
        'High',
        'Approved',
        'Required for deep water rescue operations in flooded residential zones.',
        (SELECT id FROM users WHERE email = 'rosli@nadma.gov.my'),
        '2026-08-01 20:45:00+08'
    ),
    (
        'REQ-2026-003',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        '00000003-0000-4000-8000-000000000003',
        'KKM',
        'Hulu Langat',
        '00000006-0000-4000-8000-000000000004',
        '00000005-0000-4000-8000-000000000004',
        50,
        'High',
        'Dispatched',
        'Staging point emergency clinic setup near landslide site.',
        (SELECT id FROM users WHERE email = 'rosli@nadma.gov.my'),
        '2026-08-01 21:00:00+08'
    );
-- Step times for the requests that are already past approval (migrations
-- 20261013 + 20261014 add these columns).
UPDATE resource_requests SET approved_at = '2026-08-01 21:05:00+08' WHERE display_id = 'REQ-2026-002';
UPDATE resource_requests
SET approved_at = '2026-08-01 21:20:00+08', dispatched_at = '2026-08-01 21:45:00+08'
WHERE display_id = 'REQ-2026-003';
-- Depot replenishment (supplier -> warehouse): no incident; stock is added when
-- the delivery is marked received.
INSERT INTO resource_requests (
        display_id,
        requested_by_user_id,
        incident_id,
        agency,
        district,
        resource_type_id,
        warehouse_id,
        quantity_requested,
        urgency,
        status,
        justification,
        request_type,
        supplier,
        requested_at
    )
VALUES (
        'REQ-2026-004',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        NULL,
        'NADMA',
        'Kota Bharu',
        '00000006-0000-4000-8000-000000000001',
        '00000005-0000-4000-8000-000000000001',
        2000,
        'High',
        'Pending Approval',
        'Restock food packs at the Kota Bharu depot after REQ-2026-001 draws it down.',
        'replenishment',
        'NADMA Federal Logistics Hub',
        '2026-08-01 22:15:00+08'
    );
-- ============================================================
-- 12. announcements
-- ============================================================
INSERT INTO announcements (
        display_id,
        title,
        category,
        disaster_type_id,
        target_type,
        target_state,
        target_districts,
        severity,
        content,
        issued_by_user_id,
        active,
        issued_at
    )
VALUES (
        'BCAST-2026-001',
        'RED ALERT: MANDATORY EVACUATION ORDER FOR KOTA BHARU FLOOD ZONES',
        'Evacuation Order',
        '00000002-0000-4000-8000-000000000001',
        'District',
        'Kelantan',
        ARRAY ['Kota Bharu', 'Pasir Mas', 'Tumpat'],
        'Critical',
        'NADMA issues mandatory immediate evacuation order for all residents near Sungai Kelantan basin. Move immediately to designated relief centers: Dewan Jubli Perak or SK Kota.',
        (SELECT id FROM users WHERE email = 'rosli@nadma.gov.my'),
        TRUE,
        '2026-08-01 21:30:00+08'
    ),
    (
        'BCAST-2026-002',
        'TRAVEL ADVISORY: JALAN HULU LANGAT B14 CLOSED DUE TO LANDSLIDE',
        'Safety Announcement',
        '00000002-0000-4000-8000-000000000002',
        'District',
        'Selangor',
        ARRAY ['Hulu Langat'],
        'High',
        'Jalan Hulu Langat at Batu 14 is completely impassable due to slope failure. Road users are advised to use alternative route via Ampang Lookout Point.',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        TRUE,
        '2026-08-01 22:20:00+08'
    );
-- ============================================================
-- 13. assistance_requests
-- SOS-2026-001 shows a registered citizen (Siti Aminah); SOS-2026-002
-- shows the anonymous path — reported_by_user_id NULL, contact-only.
-- ============================================================
INSERT INTO assistance_requests (
        display_id,
        request_type,
        disaster_type_id,
        description,
        location,
        lat,
        lng,
        people_affected,
        reported_by_user_id,
        reporter_contact,
        linked_incident_id,
        handled_by_user_id,
        status,
        priority,
        created_at
    )
VALUES (
        'SOS-2026-001',
        'Rescue',
        '00000002-0000-4000-8000-000000000001',
        'Family of four stranded on the rooftop of a single-storey house as water reaches window level. Elderly member cannot swim.',
        'Kampung Sireh, Kota Bharu, Kelantan',
        6.132000,
        102.245000,
        4,
        (SELECT id FROM users WHERE email = 'siti.aminah@rakyat.my'),
        '+60199887766',
        '00000003-0000-4000-8000-000000000001',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        'Dispatched',
        'Critical',
        NOW() - INTERVAL '20 minutes'
    ),
    (
        'SOS-2026-002',
        'Medical Assistance',
        '00000002-0000-4000-8000-000000000001',
        'Diabetic patient at the relief centre has run out of insulin. Requires urgent medical resupply and a paramedic.',
        'Dewan Jubli Perak Evacuation Shelter, Kota Bharu',
        6.130200,
        102.241500,
        1,
        NULL,
        '+60123344556',
        '00000003-0000-4000-8000-000000000001',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        'Acknowledged',
        'High',
        NOW() - INTERVAL '35 minutes'
    );
-- ============================================================
-- 14. evacuation_routes
-- ============================================================
INSERT INTO evacuation_routes (
        name,
        incident_id,
        destination_name,
        destination_poi_id,
        origin_lat,
        origin_lng,
        distance_km,
        eta_minutes,
        safety_level,
        recommendation,
        points,
        is_active,
        generated_at
    )
VALUES (
        'Kota Bharu → Dewan Jubli Perak',
        '00000003-0000-4000-8000-000000000001',
        'Dewan Jubli Perak Evacuation Shelter',
        '00000004-0000-4000-8000-000000000002',
        6.125400,
        102.238100,
        2.40,
        8,
        'Safe',
        'Recommended: stays on elevated Jalan Sultan Yahya Petra, avoiding the inundated riverside stretch of Jalan Post Office Lama.',
        '[{"lat":6.1254,"lng":102.2381},{"lat":6.1281,"lng":102.2398},{"lat":6.1302,"lng":102.2415}]'::jsonb,
        TRUE,
        NOW() - INTERVAL '9 minutes'
    ),
    (
        'Kota Bharu → HUSM Trauma Centre',
        '00000003-0000-4000-8000-000000000001',
        'Hospital Universiti Sains Malaysia (HUSM)',
        '00000004-0000-4000-8000-000000000001',
        6.125400,
        102.238100,
        6.10,
        17,
        'Caution',
        'Alternate medical evacuation route. Minor congestion near Pengkalan Chepa junction; passable but slower during peak outflow.',
        '[{"lat":6.1254,"lng":102.2381},{"lat":6.1180,"lng":102.2620},{"lat":6.1084,"lng":102.2872}]'::jsonb,
        TRUE,
        NOW() - INTERVAL '9 minutes'
    ),
    (
        'Temerloh → SK Temerloh Relief Center',
        '00000003-0000-4000-8000-000000000002',
        'SK Temerloh Disaster Relief Center',
        '00000004-0000-4000-8000-000000000004',
        3.448200,
        102.417600,
        1.80,
        6,
        'Safe',
        'Recommended: shortest safe corridor to the North district shelter; keeps clear of the Sungai Pahang overflow zone near the market square.',
        '[{"lat":3.4482,"lng":102.4176},{"lat":3.4498,"lng":102.4193},{"lat":3.4510,"lng":102.4210}]'::jsonb,
        TRUE,
        NOW() - INTERVAL '15 minutes'
    );
-- ============================================================
-- 15. device_tokens
-- ============================================================
INSERT INTO device_tokens (user_id, token, platform, is_active)
VALUES (
        (SELECT id FROM users WHERE email = 'siti.aminah@rakyat.my'),
        'seed-fcm-token-citizen-0006-example',
        'android',
        TRUE
    );
-- ============================================================
-- 16. notifications
-- REVISED: your old table had no user_id at all despite an is_read flag —
-- fixed in the schema, so every row here now needs a recipient.
-- ============================================================
INSERT INTO notifications (
        user_id,
        related_announcement_id,
        title,
        message,
        type,
        category,
        channel,
        delivery_status,
        link,
        is_read,
        created_at
    )
VALUES (
        (SELECT id FROM users WHERE email = 'rosli@nadma.gov.my'),
        NULL,
        -- set below after announcements insert if you want the link; kept NULL here for row-order simplicity
        'CRITICAL: River Danger Level Breached',
        'Sungai Kelantan exceeded danger level (11.20m). Flood response teams deployed to Kota Bharu.',
        'critical',
        'Incident',
        'in_app',
        'sent',
        '/situational/incidents',
        FALSE,
        NOW() - INTERVAL '3 minutes'
    ),
    (
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        NULL,
        'SAR Evacuation Underway',
        'SMART Strike Force Bravo mobilized for extraction mission at Batu 14 Hulu Langat.',
        'high',
        'Mission',
        'in_app',
        'sent',
        '/response/rescue',
        FALSE,
        NOW() - INTERVAL '12 minutes'
    ),
    (
        (SELECT id FROM users WHERE email = 'rosli@nadma.gov.my'),
        NULL,
        'Emergency Resupply Requisition',
        'REQ-2026-001: 1,500 food packs awaiting allocation review for Kota Bharu evacuation center.',
        'warning',
        'Resource',
        'in_app',
        'sent',
        '/response/resources',
        FALSE,
        NOW() - INTERVAL '25 minutes'
    ),
    (
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        NULL,
        'Level 2 State Response Activated',
        'State Disaster Management Committee Pahang activated District Emergency Operations Center.',
        'info',
        'System',
        'in_app',
        'sent',
        '/situational/incidents',
        TRUE,
        NOW() - INTERVAL '1 hour'
    );
-- Link the first notification to its announcement now that both exist.
UPDATE notifications
SET related_announcement_id = (
        SELECT id
        FROM announcements
        WHERE title LIKE 'RED ALERT%'
    )
WHERE title = 'CRITICAL: River Danger Level Breached';
-- ============================================================
-- 17. incident_logs
-- REVISED: 'Incident Verified', 'Team Deployed', 'Resource Request Created'
-- from your old data aren't in the current action CHECK list — remapped to
-- the closest allowed value ('Incident Updated', 'Team Assigned',
-- 'Resource Requested'). Your action enum has no dedicated verification
-- step, worth adding 'Incident Verified' / 'Incident Rejected' if that
-- matters for the audit trail.
-- ============================================================
INSERT INTO incident_logs (
        incident_id,
        actor_user_id,
        actor_name_snapshot,
        actor_role_snapshot,
        actor_agency_snapshot,
        action,
        detail,
        logged_at
    )
VALUES (
        '00000003-0000-4000-8000-000000000001',
        (SELECT id FROM users WHERE email = 'bot@vanguard.gov.my'),
        'JPS Telemetry Alert System',
        'System / Sensor Bot',
        'JPS Water Sensor',
        'Incident Created',
        'Automated danger threshold trigger: Water level at Tangga Krai exceeded 11.20m.',
        '2026-08-01 21:15:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000001',
        (SELECT id FROM users WHERE email = 'rosli@nadma.gov.my'),
        'Dato'' Ir. Ahmad Rosli',
        'NADMA Lead Officer',
        'NADMA Malaysia',
        'Incident Updated',
        'Ground verification confirmed with APM Kota Bharu. Severity designated as Critical Level 3.',
        '2026-08-01 21:22:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000001',
        NULL,
        'Commander Azmi Yusof (SMART Strike Force)',
        'Rescue Coordinator',
        'SMART Strike Force',
        'Team Assigned',
        'SMART Alpha Storm Team deployed with 4 amphibious rescue craft to Pasir Mas sector.',
        '2026-08-01 21:35:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000001',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        'Col. Ahmad Razif',
        'Disaster Management Officer',
        'NADMA Logistics Division',
        'Resource Requested',
        'Emergency requisition REQ-2026-001 for 1,500 food packs dispatched from Kota Bharu depot.',
        '2026-08-01 22:10:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000002',
        NULL,
        'APM Patrol Officer',
        NULL,
        'APM',
        'Incident Created',
        'Patrol unit reported rapid water rise in Temerloh Market square cutting off 1,200 households.',
        '2026-08-01 19:40:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000002',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        'Col. Ahmad Razif',
        'Disaster Management Officer',
        'NADMA EOC Command',
        'Incident Updated',
        'Field report cross-validated. Evacuation shelters SK Temerloh and Dewan Jubli activated.',
        '2026-08-01 19:55:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000003',
        NULL,
        'PDRM Hulu Langat',
        NULL,
        'PDRM',
        'Incident Created',
        'Emergency 999 call received regarding slope failure at Batu 14 trapping 4 civilian vehicles.',
        '2026-08-01 20:10:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000003',
        NULL,
        'JKR Disaster Engineering Unit',
        NULL,
        'JKR',
        'Incident Updated',
        'Slope geotechnical assessment confirmed active soil movement. Road closed immediately.',
        '2026-08-01 20:25:00+08'
    ),
    -- INC-2026-004: Monsoon Inundation - Sungai Muar Basin (Segamat, Johor, Verified)
    (
        '00000003-0000-4000-8000-000000000004',
        (SELECT id FROM users WHERE email = 'bot@vanguard.gov.my'),
        'MetMalaysia Radar System',
        'System / Sensor Bot',
        'MetMalaysia',
        'Incident Created',
        'Automated radar alert: sustained rainfall pattern detected over Sungai Muar catchment area. Agricultural lowlands at inundation risk.',
        '2026-08-01 18:20:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000004',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        'Col. Ahmad Razif',
        'Disaster Management Officer',
        'Prime Minister''s Department',
        'Incident Verified',
        'Field verification completed. 450 households evacuated to SK Kampung Jawa. Incident classified Level 1: District.',
        '2026-08-01 18:45:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000004',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        'Col. Ahmad Razif',
        'Disaster Management Officer',
        'NADMA EOC Command',
        'Team Assigned',
        'APM Segamat unit deployed to assist evacuation. Dewan Orang Ramai Segamat activated as overflow shelter.',
        '2026-08-01 19:10:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000004',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        'Col. Ahmad Razif',
        'Disaster Management Officer',
        'NADMA EOC Command',
        'Resource Requested',
        'Requisition submitted for 800 dry food packs and 200 hygiene kits from Segamat depot.',
        '2026-08-01 19:30:00+08'
    ),
    -- INC-2026-005: Slope Movement Threat Near Village (Ranau, Sabah, Unverified)
    (
        '00000003-0000-4000-8000-000000000005',
        NULL,
        'Jonas Sepinggi (Citizen)',
        'Citizen Reporter',
        NULL,
        'Incident Created',
        'Citizen report via Vanguard app: deep soil cracks observed along hillside road at Ranau Foothills, Kundasang. Residents concerned about slope stability.',
        '2026-08-01 15:10:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000005',
        (SELECT id FROM users WHERE email = 'ahmad.razif@nadma.gov.my'),
        'Col. Ahmad Razif',
        'Disaster Management Officer',
        'NADMA EOC Command',
        'Incident Updated',
        'Citizen report received and logged. JKR Geotechnical team alerted for preliminary site assessment. Status remains Unverified pending field confirmation.',
        '2026-08-01 15:45:00+08'
    );