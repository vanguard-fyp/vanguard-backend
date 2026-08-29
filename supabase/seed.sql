-- =============================================================================
-- Vanguard Emergency Disaster Management System
-- Supabase PostgreSQL Seed Data — DML
-- Run this SECOND, AFTER schema.sql
-- Insert order respects FK dependencies:
--   users → incidents → map_pois → resource_items
--   → rescue_teams → missions → resource_requests → announcements
-- =============================================================================

-- Clean truncate of all tables before re-seeding (resets state cleanly)
TRUNCATE TABLE ai_recommendations, incident_logs, announcements, resource_requests, missions, rescue_teams, resource_items, map_pois, incidents, users CASCADE;

-- Historical row retained so the analytics year filter has a 2025 dataset.
INSERT INTO incidents (id, title, type, location, state, district, lat, lng, severity, disaster_level, timestamp, source, status, affected_population, casualties_count, infrastructure_damage, accessibility_score, weather_condition, description, reporter_contact, verified_by, ai_priority_score) VALUES
('INC-HIST-2025-A7F29C', 'Northeast Monsoon Flood Response Archive', 'Flood', 'Kuala Krai', 'Kelantan', 'Kuala Krai', 5.533300, 102.199900, 'High', 'Level 2: State', '2025-12-18 09:30:00+08', 'JPS Water Sensor', 'Resolved', 8200, 0, 'Moderate', 70, 'Monsoon rain', 'Historical response record retained for annual comparison.', 'NADMA Operations Room', 'NADMA Archive Officer', 78.0);


-- ============================================================
-- 1. users (4 records)
-- ============================================================
INSERT INTO users (id, name, email, agency, role, status, last_active) VALUES
(
    'USR-01',
    'Dato'' Ir. Ahmad Rosli',
    'rosli@nadma.gov.my',
    'NADMA Malaysia',
    'Disaster Management Officer',
    'Active',
    'Just now'
),
(
    'USR-02',
    'Commander Azmi Yusof',
    'azmi@smart.gov.my',
    'SMART Strike Force',
    'Rescue Coordinator',
    'Active',
    '5 mins ago'
),
(
    'USR-03',
    'Encik Ismail Ibrahim',
    'ismail@nadma.gov.my',
    'NADMA Logistics Division',
    'Resource Manager',
    'Active',
    '12 mins ago'
),
(
    'USR-04',
    'Dr. Noraini Tan Abdullah',
    'noraini@jpm.gov.my',
    'Prime Minister''s Department',
    'Government Administrator',
    'Active',
    '1 hour ago'
);


-- ============================================================
-- 2. incidents (5 records)
-- ============================================================
INSERT INTO incidents (
    id, title, type, location, state, district,
    lat, lng, severity, disaster_level, timestamp, source, status,
    affected_population, casualties_count, infrastructure_damage,
    accessibility_score, weather_condition, description,
    reporter_contact, verified_by, ai_priority_score
) VALUES
(
    'INC-2026-001',
    'Severe River Flooding - Sungai Kelantan Overflow',
    'Flood',
    'Kota Bharu & Pasir Mas',
    'Kelantan', 'Kota Bharu',
    6.125400, 102.238100,
    'Critical', 'Level 3: Federal',
    '2026-08-01 21:15:00+08',
    'JPS Water Sensor', 'Responding',
    34500, 2, 'Severe',
    35, 'Heavy Monsoon Rain (85mm/hr)',
    'Sungai Kelantan water level breached Danger Stage (11.20m). Major arterial roads inundated up to 1.8 meters. Power grid isolated for safety.',
    'JPS Kelantan Telemetry Command',
    'NADMA Operations Officer (Dato'' Rosli)',
    94.5
),
(
    'INC-2026-002',
    'Flash Flood & River Inundation - Sungai Pahang',
    'Flash Flood',
    'Temerloh Town & Mentakab',
    'Pahang', 'Temerloh',
    3.448200, 102.417600,
    'High', 'Level 2: State',
    '2026-08-01 19:40:00+08',
    'APM Patrol', 'Verified',
    14200, 0, 'Moderate',
    58, 'Continuous Moderate Rain',
    'Water levels rising steadily near Temerloh Market square. 1,200 households cut off from main access road. Relief centers activated.',
    'APM Temerloh Operation Room',
    'State Disaster Committee Pahang',
    82.0
),
(
    'INC-2026-003',
    'Hillside Slope Failure & Landslide',
    'Landslide',
    'Batu 14, Hulu Langat',
    'Selangor', 'Hulu Langat',
    3.109800, 101.795200,
    'High', 'Level 2: State',
    '2026-08-01 22:05:00+08',
    'Citizen Report', 'Responding',
    680, 1, 'Severe',
    20, 'Thunderstorm & Gusts',
    'Soil collapse triggered by prolonged rain blocked Jalan Hulu Langat. 4 vehicles trapped under debris. SMART unit deployed.',
    'Mohd Azlan (+6012-3456789)',
    'BOMBA Hulu Langat Station Commander',
    88.5
),
(
    'INC-2026-004',
    'Monsoon Inundation - Sungai Muar Basin',
    'Flood',
    'Segamat & Kampung Jawa',
    'Johor', 'Segamat',
    2.506400, 102.815800,
    'Medium', 'Level 1: District',
    '2026-08-01 18:20:00+08',
    'MetMalaysia Radar', 'Verified',
    4100, 0, 'Minor',
    75, 'Light Rain',
    'Low-lying agricultural areas inundated. 450 victims evacuated to SK Kampung Jawa shelter.',
    'PDRM Segamat Operations',
    'District Officer Segamat',
    61.2
),
(
    'INC-2026-005',
    'Slope Movement Threat Near Village',
    'Landslide',
    'Ranau Foothills, Kundasang',
    'Sabah', 'Ranau',
    5.953100, 116.664200,
    'Medium', 'Level 1: District',
    '2026-08-01 15:10:00+08',
    'Citizen Report', 'Unverified',
    320, 0, 'Minor',
    65, 'Misty Cloud & Light Drizzle',
    'Local residents reported deep soil cracks along hillside road. Precautionary assessment required by JKR Geotechnical team.',
    'Jonas Sepinggi (+6019-8877665)',
    'Pending Verification',
    54.0
);


-- ============================================================
-- 3. map_pois (6 records)
-- ============================================================
INSERT INTO map_pois (id, name, category, lat, lng, status, capacity_current, capacity_max, details, contact) VALUES
(
    'POI-001',
    'Hospital Universiti Sains Malaysia (HUSM)',
    'Hospital',
    6.108400, 102.287200,
    'Operational', 410, 500,
    'Trauma & Emergency Unit on High Alert. 12 ICUs reserved for disaster victims.',
    '+609-7673000'
),
(
    'POI-002',
    'Dewan Jubli Perak Evacuation Shelter',
    'Shelter',
    6.130200, 102.241500,
    'Near Capacity', 850, 1000,
    'Equipped with medical bay, JKM food distribution center, and clean water tankers.',
    '+609-7441234'
),
(
    'POI-003',
    'SMART Team Heavy Rescue Staging Post',
    'Rescue Team',
    6.141500, 102.254000,
    'Active', NULL, NULL,
    'Deploying amphibious assault boats and search dogs to flood sectors.',
    'SMART Base Op Centre'
),
(
    'POI-004',
    'SK Temerloh Disaster Relief Center',
    'School',
    3.451000, 102.421000,
    'Operational', 320, 600,
    'Primary evacuation shelter for Temerloh North district.',
    '+609-2961122'
),
(
    'POI-005',
    'TNB Main Substation Kota Bharu East',
    'Utility',
    6.118000, 102.261000,
    'Damaged', NULL, NULL,
    'Submerged under 1.2m water. Emergency generator fallback active.',
    'TNB Careline 15454'
),
(
    'POI-006',
    'Jalan Hulu Langat B14 Closure',
    'Road Closure',
    3.109500, 101.794800,
    'Damaged', NULL, NULL,
    'Total road block due to 4,000 cu.m soil slide. Heavy machinery clearing.',
    'JKR Disaster Hotline'
);


-- ============================================================
-- 4. resource_items (5 records)
-- ============================================================
INSERT INTO resource_items (id, name, category, unit, stock_level, min_threshold, warehouse_location, status) VALUES
(
    'RES-001',
    'Ready-to-Eat Emergency Food Packs (Retort)',
    'Food',
    'boxes (24 meals)',
    4500, 1000,
    'NADMA Central Depot Subang',
    'Sufficient'
),
(
    'RES-002',
    'Portable Water Purification Units (High-Capacity)',
    'Emergency supplies',
    'units',
    18, 15,
    'APM Regional Logistics Kuantan',
    'Low Stock'
),
(
    'RES-003',
    'Inflatable Evacuation Rescue Boats (Engine 40HP)',
    'Vehicles',
    'vessels',
    8, 12,
    'BOMBA Regional Base Machang',
    'Critical'
),
(
    'RES-004',
    'Disaster Medical Trauma Kits',
    'Medical supplies',
    'kits',
    320, 100,
    'Ministry of Health Depot Sepang',
    'Sufficient'
),
(
    'RES-005',
    'Emergency Folding Beds (Canvas)',
    'Emergency supplies',
    'units',
    1200, 500,
    'JKM Warehouse Kota Bharu',
    'Sufficient'
);


-- ============================================================
-- 5. rescue_teams (5 records)
-- NOTE: assigned_incident_id references incidents table
-- ============================================================
INSERT INTO rescue_teams (
    id, name, agency, personnel_count, vehicles,
    current_location, lat, lng, status,
    assigned_incident_id, contact_number, commander
) VALUES
(
    'TEAM-SMART-01',
    'SMART Alpha Disaster Strike Force',
    'SMART', 35,
    ARRAY['Amphibious Vehicle x2', 'Rescue Boat x4', 'K9 Unit'],
    'Kota Bharu Staging Ground',
    6.128000, 102.242000,
    'Deployed', 'INC-2026-001',
    '+6012-9988111',
    'Commander Azmi Yusof (SMART)'
),
(
    'TEAM-BOMBA-04',
    'BOMBA Water Rescue Unit (PPDA)',
    'BOMBA', 24,
    ARRAY['Water Rescue Truck x3', 'Inflatable Boat x6'],
    'Temerloh River Sector 2',
    3.449000, 102.418000,
    'Deployed', 'INC-2026-002',
    '+6019-3322110',
    'Officer Ridzuan Ahmad (BOMBA)'
),
(
    'TEAM-APM-08',
    'APM Rapid Logistics Response Team',
    'APM', 40,
    ARRAY['4x4 Offroad Truck x6', 'Medical Ambulance x2'],
    'Segamat Sub-Base',
    2.508000, 102.817000,
    'Available', NULL,
    '+6013-7766554',
    'Captain Nurul Ain (APM)'
),
(
    'TEAM-PDRM-02',
    'PDRM Public Order & Marine Unit',
    'PDRM', 50,
    ARRAY['Patrol Craft x3', 'Tactical Truck x4'],
    'Kota Bharu Command HQ',
    6.121000, 102.235000,
    'Deployed', 'INC-2026-001',
    '+609-7455222',
    'Supt. Hairul Nizam (PDRM)'
),
(
    'TEAM-ATM-05',
    'ATM 10 Brigade Royal Malay Regiment',
    'ATM', 120,
    ARRAY['Military Truck 3-Ton x10', 'Helicopter EC725 x1'],
    'Hulu Langat Landslide Sector',
    3.109000, 101.796000,
    'Deployed', 'INC-2026-003',
    '+603-9051234',
    'Lt. Kol. Faizal Hashim (ATM)'
);


-- ============================================================
-- 6. missions (3 records)
-- NOTE: incident_id → incidents, assigned_team_id → rescue_teams
-- ============================================================
INSERT INTO missions (
    id, title, incident_id, incident_location,
    assigned_team_id, team_name, agency,
    priority, status, assigned_time, estimated_completion, objective
) VALUES
(
    'MIS-2026-801',
    'Mass Evacuation of Kampung Sireh Residents',
    'INC-2026-001', 'Kampung Sireh, Kota Bharu',
    'TEAM-SMART-01', 'SMART Alpha Disaster Strike Force', 'SMART',
    'Critical', 'In Progress',
    '2026-08-01 21:45:00+08',
    '2026-08-02 04:00:00+08',
    'Evacuate 350 stranded villagers via boats to Dewan Jubli Perak shelter.'
),
(
    'MIS-2026-802',
    'Search & Rescue at Hulu Langat Landslide',
    'INC-2026-003', 'Batu 14, Hulu Langat',
    'TEAM-ATM-05', 'ATM 10 Brigade Royal Malay Regiment', 'ATM',
    'High', 'In Progress',
    '2026-08-01 22:30:00+08',
    '2026-08-02 06:00:00+08',
    'Clear landslide debris, locate trapped vehicles, and secure slope perimeter.'
),
(
    'MIS-2026-803',
    'Temerloh Riverbank Patrol & Barrier Setup',
    'INC-2026-002', 'Temerloh Town Center',
    'TEAM-BOMBA-04', 'BOMBA Water Rescue Unit (PPDA)', 'BOMBA',
    'High', 'In Progress',
    '2026-08-01 20:15:00+08',
    '2026-08-02 02:00:00+08',
    'Assist JKM in relocating elderly citizens and monitor flood barrier stability.'
);


-- ============================================================
-- 7. resource_requests (3 records)
-- NOTE: resource_item_id is a soft FK to resource_items
-- ============================================================
INSERT INTO resource_requests (
    id, request_id, requestor_name, agency, district,
    resource_category, resource_item_id, item_requested,
    quantity_requested, unit, urgency, status,
    timestamp, justification, approved_by
) VALUES
(
    'REQ-2026-901', 'REQ-901',
    'Encik Zulkifli (District Relief Lead)',
    'JKM Kelantan', 'Kota Bharu',
    'Food', 'RES-001',
    'Ready-to-Eat Emergency Food Packs (Retort)',
    1500, 'boxes',
    'Critical', 'Pending Approval',
    '2026-08-01 22:10:00+08',
    'Depot stock at Dewan Jubli Perak shelter depleted due to influx of 850 evacuees.',
    NULL
),
(
    'REQ-2026-902', 'REQ-902',
    'Major Hisham (APM Kuantan)',
    'APM', 'Temerloh',
    'Vehicles', 'RES-003',
    'Inflatable Evacuation Rescue Boats (Engine 40HP)',
    4, 'vessels',
    'High', 'Approved',
    '2026-08-01 20:45:00+08',
    'Required for deep water rescue operations in flooded residential zones.',
    'Resource Director Ismail (NADMA)'
),
(
    'REQ-2026-903', 'REQ-903',
    'Dr. Sarah (KKM Hulu Langat)',
    'KKM', 'Hulu Langat',
    'Medical supplies', 'RES-004',
    'Disaster Medical Trauma Kits',
    50, 'kits',
    'High', 'Dispatched',
    '2026-08-01 21:00:00+08',
    'Staging point emergency clinic setup near landslide site.',
    'Resource Director Ismail (NADMA)'
);


-- ============================================================
-- 8. announcements (2 records)
-- ============================================================
INSERT INTO announcements (
    id, title, category, target_state, target_districts,
    severity, content, channels, issued_by, timestamp, active
) VALUES
(
    'ANN-2026-101',
    'RED ALERT: MANDATORY EVACUATION ORDER FOR KOTA BHARU FLOOD ZONES',
    'Evacuation Order',
    'Kelantan',
    ARRAY['Kota Bharu', 'Pasir Mas', 'Tumpat'],
    'Critical',
    'NADMA issues mandatory immediate evacuation order for all residents near Sungai Kelantan basin. Move immediately to designated relief centers: Dewan Jubli Perak or SK Kota.',
    ARRAY['SMS Broadcast', 'MyJPJ App', 'NADMA Portal', 'TV/Radio Alert'],
    'Director General of NADMA Malaysia',
    '2026-08-01 21:30:00+08',
    TRUE
),
(
    'ANN-2026-102',
    'TRAVEL ADVISORY: JALAN HULU LANGAT B14 CLOSED DUE TO LANDSLIDE',
    'Safety Announcement',
    'Selangor',
    ARRAY['Hulu Langat'],
    'High',
    'Jalan Hulu Langat at Batu 14 is completely impassable due to slope failure. Road users are advised to use alternative route via Ampang Lookout Point.',
    ARRAY['MyJPJ App', 'NADMA Portal'],
    'JKR & PDRM Disaster Management Committee',
    '2026-08-01 22:20:00+08',
    TRUE
);


-- ============================================================
-- 9. incident_logs (Operational Audit Logs)
-- ============================================================
INSERT INTO incident_logs (incident_id, actor, action, detail, logged_at) VALUES
-- Logs for INC-2026-001 (Sungai Kelantan Overflow)
(
    'INC-2026-001',
    'JPS Telemetry Alert System',
    'Incident Created',
    'Automated danger threshold trigger: Water level at Tangga Krai exceeded 11.20m.',
    '2026-08-01 21:15:00+08'
),
(
    'INC-2026-001',
    'Dato'' Ir. Ahmad Rosli (NADMA)',
    'Incident Verified',
    'Ground verification confirmed with APM Kota Bharu. Severity designated as Critical Level 3.',
    '2026-08-01 21:22:00+08'
),
(
    'INC-2026-001',
    'Commander Azmi Yusof (SMART)',
    'Team Deployed',
    'SMART Alpha Storm Team deployed with 4 amphibious rescue craft to Pasir Mas sector.',
    '2026-08-01 21:35:00+08'
),
(
    'INC-2026-001',
    'Encik Ismail Ibrahim (Logistics)',
    'Resource Request Created',
    'Emergency requisition REQ-901 for 1,500 food packs dispatched from Kota Bharu depot.',
    '2026-08-01 22:10:00+08'
),

-- Logs for INC-2026-002 (Temerloh Flash Flood)
(
    'INC-2026-002',
    'APM Patrol Officer',
    'Incident Created',
    'Patrol unit reported rapid water rise in Temerloh Market square cutting off 1,200 households.',
    '2026-08-01 19:40:00+08'
),
(
    'INC-2026-002',
    'State Disaster Committee Pahang',
    'Incident Verified',
    'Field report cross-validated. Evacuation shelters SK Temerloh and Dewan Jubli activated.',
    '2026-08-01 19:55:00+08'
),
(
    'INC-2026-002',
    'BOMBA Dispatch Center',
    'Mission Assigned',
    'BOMBA Water Rescue Unit 1 mobilized for deep-water residential evacuation.',
    '2026-08-01 20:30:00+08'
),

-- Logs for INC-2026-003 (Hulu Langat Landslide)
(
    'INC-2026-003',
    'PDRM Hulu Langat',
    'Incident Created',
    'Emergency 999 call received regarding slope failure at Batu 14 trapping 4 civilian vehicles.',
    '2026-08-01 20:10:00+08'
),
(
    'INC-2026-003',
    'JKR Disaster Engineering Unit',
    'Incident Verified',
    'Slope geotechnical assessment confirmed active soil movement. Road closed immediately.',
    '2026-08-01 20:25:00+08'
),
(
    'INC-2026-003',
    'KKM Emergency Medical Lead',
    'Medical Requisition Dispatched',
    'Disaster Trauma kits (REQ-903) en route to onsite medical command tent.',
    '2026-08-01 21:00:00+08'
);


-- ============================================================
-- 10. ai_recommendations (AI Decision & HIL Advisories)
-- ============================================================
INSERT INTO ai_recommendations (
    id, entity_type, entity_id, action_text, rationale,
    confidence, risk_level, stream_status, model_used, is_active, generated_at
) VALUES
(
    'REC-2026-001',
    'team',
    'TEAM-01',
    'Deploy specialized shallow-draft swiftwater craft to Section 4B. Prioritize rooftop extractions before nightfall.',
    'Water levels at Pasir Mas are cresting at +0.15m/hr. Current team composition (12 swiftwater specialists) matches hydrological risk profile.',
    94,
    'Critical',
    'complete',
    'rule-based-v1',
    TRUE,
    '2026-08-01 21:30:00+08'
),
(
    'REC-2026-002',
    'team',
    'TEAM-02',
    'Establish boat staging point at Jalan Tengku Ismail. Coordinate with APM for civilian shuttle to SK Temerloh.',
    'Access via main bridge is cut off; downstream current velocity is moderate (1.8m/s). Team 2 has 2 high-capacity inflatable rescue vessels.',
    88,
    'High',
    'complete',
    'rule-based-v1',
    TRUE,
    '2026-08-01 20:15:00+08'
),
(
    'REC-2026-003',
    'team',
    'TEAM-03',
    'Maintain rapid response posture at Hulu Langat sector base. Pre-stage 4WD convoy along secondary bypass route.',
    'Primary access blocked by landslide at KM14. Alternative forestry trail viable for lightweight high-clearance vehicles only.',
    82,
    'Medium',
    'complete',
    'rule-based-v1',
    TRUE,
    '2026-08-01 20:40:00+08'
),
(
    'REC-2026-004',
    'team',
    'TEAM-04',
    'Deploy perimeter control and drone thermal mapping at Butterworth industrial boundary.',
    'Wind vector NW at 14 knots carrying toxic smoke toward residential zone 3. Evacuation zone buffer must expand by 500m.',
    91,
    'High',
    'complete',
    'rule-based-v1',
    TRUE,
    '2026-08-01 22:05:00+08'
),
(
    'REC-2026-005',
    'team',
    'TEAM-05',
    'Set up field triage unit at Dewan Jubli Perak. Mobilize oxygen concentrators and pediatric trauma packs.',
    'Shelter population reached 850 evacuees with 42 vulnerable infants and elderly requiring health screening.',
    86,
    'Medium',
    'complete',
    'rule-based-v1',
    TRUE,
    '2026-08-01 21:45:00+08'
);
