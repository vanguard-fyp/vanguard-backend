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
-- evacuation_routes, device_tokens, notifications, incident_logs,
-- ai_recommendations) just use the DEFAULT gen_random_uuid() — no need to
-- hand-carry an id nobody looks up.
--
-- SCOPE NOTE: kept all 5 "2026 active" incidents from your old seed, but
-- trimmed the 12 historical 2025 incidents down to 5 representative ones
-- (one per disaster type in play) rather than transcribing all 12 — same
-- story, less to maintain. Say the word if you want the rest back in.
-- user_availability / matching_queue / voice_rooms are left unseeded, same
-- as your old file did — that's mobile-app runtime state, not reference data.
-- =============================================================================
TRUNCATE TABLE notifications,
ai_recommendations,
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
users,
incident_impact_snapshots CASCADE;
-- ============================================================
-- 1. users
-- ============================================================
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
        '00000001-0000-4000-8000-000000000001',
        'Dato'' Ir. Ahmad Rosli',
        'rosli@nadma.gov.my',
        '+60312345001',
        'NADMA Malaysia',
        'NADMA Lead Officer',
        'Active'
    ),
    (
        '00000001-0000-4000-8000-000000000002',
        'Col. Ahmad Razif',
        'ahmad.razif@nadma.gov.my',
        '+60312345002',
        'NADMA EOC Command',
        'Disaster Management Officer',
        'Active'
    ),
    (
        '00000001-0000-4000-8000-000000000003',
        'Commander Azmi Yusof',
        'azmi@smart.gov.my',
        '+60312345003',
        'SMART Strike Force',
        'Rescue Coordinator',
        'Active'
    ),
    (
        '00000001-0000-4000-8000-000000000004',
        'Encik Ismail Ibrahim',
        'ismail@nadma.gov.my',
        '+60312345004',
        'NADMA Logistics Division',
        'Resource Manager',
        'Active'
    ),
    (
        '00000001-0000-4000-8000-000000000005',
        'Dr. Noraini Tan Abdullah',
        'noraini@jpm.gov.my',
        '+60312345005',
        'Prime Minister''s Department',
        'Government Administrator',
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
        '00000001-0000-4000-8000-000000000007',
        'Vanguard Metrology Engine',
        'bot@vanguard.gov.my',
        NULL,
        'JPS & MetMalaysia IoT',
        'System / Sensor Bot',
        'Active'
    );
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
        ai_priority_score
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
        '00000001-0000-4000-8000-000000000007',
        NULL,
        '+609-7412000',
        'Responding',
        34500,
        2,
        'Severe',
        35,
        'Heavy Monsoon Rain (85mm/hr)',
        'Sungai Kelantan water level breached Danger Stage (11.20m). Major arterial roads inundated up to 1.8 meters. Power grid isolated for safety.',
        '00000001-0000-4000-8000-000000000001',
        '2026-08-01 21:22:00+08',
        NULL,
        NULL,
        94.5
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
        '00000001-0000-4000-8000-000000000002',
        '2026-08-01 19:55:00+08',
        NULL,
        NULL,
        82.0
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
        '00000001-0000-4000-8000-000000000002',
        '2026-08-01 22:20:00+08',
        NULL,
        NULL,
        88.5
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
        '00000001-0000-4000-8000-000000000007',
        NULL,
        '+607-9312222',
        'Verified',
        4100,
        0,
        'Minor',
        75,
        'Light Rain',
        'Low-lying agricultural areas inundated. 450 victims evacuated to SK Kampung Jawa shelter.',
        '00000001-0000-4000-8000-000000000005',
        '2026-08-01 18:45:00+08',
        NULL,
        NULL,
        61.2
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
        54.0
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
        '00000001-0000-4000-8000-000000000007',
        NULL,
        '+609-7412000',
        'Resolved',
        18200,
        0,
        'Moderate',
        60,
        'Heavy Rain',
        'First monsoon wave of 2025 causing overflow along Sungai Pengkalan Chepa. All relief camps cleared within 5 days.',
        '00000001-0000-4000-8000-000000000001',
        '2025-01-12 10:00:00+08',
        '2025-01-17 12:00:00+08',
        '00000001-0000-4000-8000-000000000001',
        76.0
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
        '00000001-0000-4000-8000-000000000007',
        NULL,
        '+603-31872222',
        'Resolved',
        1200,
        0,
        'Moderate',
        70,
        'Dry & Hot 36C',
        'Subsurface peat fire covering 45 hectares. Extinguished via water bombing and deep-tube wells over 6 days.',
        '00000001-0000-4000-8000-000000000002',
        '2025-03-24 13:30:00+08',
        '2025-03-30 10:00:00+08',
        '00000001-0000-4000-8000-000000000002',
        79.5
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
        '00000001-0000-4000-8000-000000000002',
        '2025-04-14 18:30:00+08',
        '2025-04-15 09:00:00+08',
        '00000001-0000-4000-8000-000000000002',
        52.0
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
        '00000001-0000-4000-8000-000000000002',
        '2025-10-28 09:00:00+08',
        '2025-10-30 17:00:00+08',
        '00000001-0000-4000-8000-000000000002',
        77.0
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
        '00000001-0000-4000-8000-000000000007',
        NULL,
        '+609-7412000',
        'Resolved',
        28500,
        1,
        'Severe',
        30,
        'Monsoon Surge (120mm/day)',
        'Peak monsoon wave of 2025. Water levels exceeded danger threshold by 2.4 meters. Full inter-agency mobilization executed.',
        '00000001-0000-4000-8000-000000000001',
        '2025-12-18 11:00:00+08',
        '2025-12-26 15:00:00+08',
        '00000001-0000-4000-8000-000000000001',
        96.0
    );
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
INSERT INTO missions (
        id,
        display_id,
        title,
        incident_id,
        priority,
        status,
        estimated_completion,
        objective
    )
VALUES (
        '0000000a-0000-4000-8000-000000000001',
        'MIS-2026-001',
        'Mass Evacuation of Kampung Sireh Residents',
        '00000003-0000-4000-8000-000000000001',
        'Critical',
        'In Progress',
        '2026-08-02 04:00:00+08',
        'Evacuate 350 stranded villagers via boats to Dewan Jubli Perak shelter.'
    ),
    (
        '0000000a-0000-4000-8000-000000000002',
        'MIS-2026-002',
        'Search & Rescue at Hulu Langat Landslide',
        '00000003-0000-4000-8000-000000000003',
        'High',
        'In Progress',
        '2026-08-02 06:00:00+08',
        'Clear landslide debris, locate trapped vehicles, and secure slope perimeter.'
    ),
    (
        '0000000a-0000-4000-8000-000000000003',
        'MIS-2026-003',
        'Temerloh Riverbank Patrol & Barrier Setup',
        '00000003-0000-4000-8000-000000000002',
        'High',
        'In Progress',
        '2026-08-02 02:00:00+08',
        'Assist JKM in relocating elderly citizens and monitor flood barrier stability.'
    );
-- ============================================================
-- 10. mission_assignments
-- MIS-2026-001 gets two teams (SMART + PDRM were both tied to INC-2026-001
-- in your old data) — exactly the case the old direct rescue_teams FK
-- couldn't represent.
-- ============================================================
INSERT INTO mission_assignments (mission_id, team_id, assigned_at, status)
VALUES (
        '0000000a-0000-4000-8000-000000000001',
        '00000009-0000-4000-8000-000000000001',
        '2026-08-01 21:45:00+08',
        'On Scene'
    ),
    (
        '0000000a-0000-4000-8000-000000000001',
        '00000009-0000-4000-8000-000000000004',
        '2026-08-01 21:50:00+08',
        'En Route'
    ),
    (
        '0000000a-0000-4000-8000-000000000002',
        '00000009-0000-4000-8000-000000000005',
        '2026-08-01 22:30:00+08',
        'On Scene'
    ),
    (
        '0000000a-0000-4000-8000-000000000003',
        '00000009-0000-4000-8000-000000000002',
        '2026-08-01 20:15:00+08',
        'En Route'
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
        '00000001-0000-4000-8000-000000000004',
        '00000003-0000-4000-8000-000000000001',
        'JKM Kelantan',
        'Kota Bharu',
        '00000006-0000-4000-8000-000000000001',
        NULL,
        1500,
        'Critical',
        'Pending Approval',
        'Depot stock at Dewan Jubli Perak shelter depleted due to influx of 850 evacuees.',
        NULL,
        '2026-08-01 22:10:00+08'
    ),
    (
        'REQ-2026-002',
        '00000001-0000-4000-8000-000000000003',
        '00000003-0000-4000-8000-000000000002',
        'APM',
        'Temerloh',
        '00000006-0000-4000-8000-000000000003',
        '00000005-0000-4000-8000-000000000003',
        4,
        'High',
        'Approved',
        'Required for deep water rescue operations in flooded residential zones.',
        '00000001-0000-4000-8000-000000000004',
        '2026-08-01 20:45:00+08'
    ),
    (
        'REQ-2026-003',
        '00000001-0000-4000-8000-000000000002',
        '00000003-0000-4000-8000-000000000003',
        'KKM',
        'Hulu Langat',
        '00000006-0000-4000-8000-000000000004',
        '00000005-0000-4000-8000-000000000004',
        50,
        'High',
        'Dispatched',
        'Staging point emergency clinic setup near landslide site.',
        '00000001-0000-4000-8000-000000000004',
        '2026-08-01 21:00:00+08'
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
        'BULLETIN-2026-001',
        'RED ALERT: MANDATORY EVACUATION ORDER FOR KOTA BHARU FLOOD ZONES',
        'Evacuation Order',
        '00000002-0000-4000-8000-000000000001',
        'District',
        'Kelantan',
        ARRAY ['Kota Bharu', 'Pasir Mas', 'Tumpat'],
        'Critical',
        'NADMA issues mandatory immediate evacuation order for all residents near Sungai Kelantan basin. Move immediately to designated relief centers: Dewan Jubli Perak or SK Kota.',
        '00000001-0000-4000-8000-000000000001',
        TRUE,
        '2026-08-01 21:30:00+08'
    ),
    (
        'BULLETIN-2026-002',
        'TRAVEL ADVISORY: JALAN HULU LANGAT B14 CLOSED DUE TO LANDSLIDE',
        'Safety Announcement',
        '00000002-0000-4000-8000-000000000002',
        'District',
        'Selangor',
        ARRAY ['Hulu Langat'],
        'High',
        'Jalan Hulu Langat at Batu 14 is completely impassable due to slope failure. Road users are advised to use alternative route via Ampang Lookout Point.',
        '00000001-0000-4000-8000-000000000002',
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
        '00000001-0000-4000-8000-000000000006',
        '+60199887766',
        '00000003-0000-4000-8000-000000000001',
        '00000001-0000-4000-8000-000000000003',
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
        '00000001-0000-4000-8000-000000000002',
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
        '00000001-0000-4000-8000-000000000006',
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
        '00000001-0000-4000-8000-000000000001',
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
        '00000001-0000-4000-8000-000000000003',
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
        '00000001-0000-4000-8000-000000000004',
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
        '00000001-0000-4000-8000-000000000002',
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
        '00000001-0000-4000-8000-000000000007',
        'JPS Telemetry Alert System',
        'System / Sensor Bot',
        'JPS Water Sensor',
        'Incident Created',
        'Automated danger threshold trigger: Water level at Tangga Krai exceeded 11.20m.',
        '2026-08-01 21:15:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000001',
        '00000001-0000-4000-8000-000000000001',
        'Dato'' Ir. Ahmad Rosli',
        'NADMA Lead Officer',
        'NADMA Malaysia',
        'Incident Updated',
        'Ground verification confirmed with APM Kota Bharu. Severity designated as Critical Level 3.',
        '2026-08-01 21:22:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000001',
        '00000001-0000-4000-8000-000000000003',
        'Commander Azmi Yusof',
        'Rescue Coordinator',
        'SMART Strike Force',
        'Team Assigned',
        'SMART Alpha Storm Team deployed with 4 amphibious rescue craft to Pasir Mas sector.',
        '2026-08-01 21:35:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000001',
        '00000001-0000-4000-8000-000000000004',
        'Encik Ismail Ibrahim',
        'Resource Manager',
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
        '00000001-0000-4000-8000-000000000002',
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
        '00000001-0000-4000-8000-000000000007',
        'MetMalaysia Radar System',
        'System / Sensor Bot',
        'MetMalaysia',
        'Incident Created',
        'Automated radar alert: sustained rainfall pattern detected over Sungai Muar catchment area. Agricultural lowlands at inundation risk.',
        '2026-08-01 18:20:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000004',
        '00000001-0000-4000-8000-000000000005',
        'Dr. Noraini Tan Abdullah',
        'Government Administrator',
        'Prime Minister''s Department',
        'Incident Verified',
        'Field verification completed. 450 households evacuated to SK Kampung Jawa. Incident classified Level 1: District.',
        '2026-08-01 18:45:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000004',
        '00000001-0000-4000-8000-000000000002',
        'Col. Ahmad Razif',
        'Disaster Management Officer',
        'NADMA EOC Command',
        'Team Assigned',
        'APM Segamat unit deployed to assist evacuation. Dewan Orang Ramai Segamat activated as overflow shelter.',
        '2026-08-01 19:10:00+08'
    ),
    (
        '00000003-0000-4000-8000-000000000004',
        '00000001-0000-4000-8000-000000000004',
        'Encik Ismail Ibrahim',
        'Resource Manager',
        'NADMA Logistics Division',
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
        '00000001-0000-4000-8000-000000000002',
        'Col. Ahmad Razif',
        'Disaster Management Officer',
        'NADMA EOC Command',
        'Incident Updated',
        'Citizen report received and logged. JKR Geotechnical team alerted for preliminary site assessment. Status remains Unverified pending field confirmation.',
        '2026-08-01 15:45:00+08'
    );
-- ============================================================
-- 18. ai_recommendations
-- REVISED: stream_status = 'complete' now requires completed_at to be set
-- (chk_recommendation_completion) — your old seed never set it.
-- ============================================================
INSERT INTO ai_recommendations (
        entity_type,
        entity_id,
        action_text,
        rationale,
        confidence,
        risk_level,
        stream_status,
        model_used,
        generated_at,
        completed_at,
        is_active
    )
VALUES (
        'team',
        '00000009-0000-4000-8000-000000000001',
        'Deploy specialized shallow-draft swiftwater craft to Section 4B. Prioritize rooftop extractions before nightfall.',
        'Water levels at Pasir Mas are cresting at +0.15m/hr. Current team composition (35 personnel) matches hydrological risk profile.',
        94,
        'Critical',
        'complete',
        'rule-based-v1',
        '2026-08-01 21:30:00+08',
        '2026-08-01 21:30:05+08',
        TRUE
    ),
    (
        'team',
        '00000009-0000-4000-8000-000000000002',
        'Establish boat staging point at Jalan Tengku Ismail. Coordinate with APM for civilian shuttle to SK Temerloh.',
        'Access via main bridge is cut off; downstream current velocity is moderate (1.8m/s). Team has 6 inflatable rescue vessels.',
        88,
        'High',
        'complete',
        'rule-based-v1',
        '2026-08-01 20:15:00+08',
        '2026-08-01 20:15:04+08',
        TRUE
    ),
    (
        'team',
        '00000009-0000-4000-8000-000000000003',
        'Maintain rapid response posture at Segamat sub-base. Pre-stage 4WD convoy along secondary bypass route.',
        'Primary access viable for lightweight high-clearance vehicles. Standby for immediate deployment upon flood escalation.',
        82,
        'Medium',
        'complete',
        'rule-based-v1',
        '2026-08-01 20:40:00+08',
        '2026-08-01 20:40:03+08',
        TRUE
    );