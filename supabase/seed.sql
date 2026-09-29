-- =============================================================================
-- Vanguard Emergency Disaster Management System
-- Supabase PostgreSQL Seed Data — DML
-- Industry Standard: UUID Internal PKs + Clean Public Display IDs
-- Run this SECOND, AFTER schema.sql
-- =============================================================================

TRUNCATE TABLE notifications, ai_recommendations, incident_logs, announcements, resource_requests, missions, rescue_teams, resource_items, map_pois, incidents, users CASCADE;

-- ============================================================
-- 1. users
-- ============================================================
INSERT INTO users (id, name, email, phone_number, agency, role, status, last_active) VALUES
(
    'usr-8f3e1b2a-0001-4c91-9a72-f1d2e3a4b501',
    'Dato'' Ir. Ahmad Rosli',
    'rosli@nadma.gov.my',
    '+60312345001',
    'NADMA Malaysia',
    'NADMA Lead Officer',
    'Active',
    'Just now'
),
(
    'usr-8f3e1b2a-0002-4c91-9a72-f1d2e3a4b502',
    'Col. Ahmad Razif',
    'ahmad.razif@nadma.gov.my',
    '+60312345002',
    'NADMA EOC Command',
    'Disaster Management Officer',
    'Active',
    'Just now'
),
(
    'usr-8f3e1b2a-0003-4c91-9a72-f1d2e3a4b503',
    'Commander Azmi Yusof',
    'azmi@smart.gov.my',
    '+60312345003',
    'SMART Strike Force',
    'Rescue Coordinator',
    'Active',
    '5 mins ago'
),
(
    'usr-8f3e1b2a-0004-4c91-9a72-f1d2e3a4b504',
    'Encik Ismail Ibrahim',
    'ismail@nadma.gov.my',
    '+60312345004',
    'NADMA Logistics Division',
    'Resource Manager',
    'Active',
    '12 mins ago'
),
(
    'usr-8f3e1b2a-0005-4c91-9a72-f1d2e3a4b505',
    'Dr. Noraini Tan Abdullah',
    'noraini@jpm.gov.my',
    '+60312345005',
    'Prime Minister''s Department',
    'Government Administrator',
    'Active',
    '1 hour ago'
),
(
    'usr-8f3e1b2a-0006-4c91-9a72-f1d2e3a4b506',
    'Siti Aminah (Citizen)',
    'siti.aminah@rakyat.my',
    '+60198887766',
    'Public Citizen',
    'Citizen Reporter',
    'Active',
    '10 mins ago'
),
(
    'usr-8f3e1b2a-0007-4c91-9a72-f1d2e3a4b507',
    'Vanguard Metrology Engine',
    'bot@vanguard.gov.my',
    NULL,
    'JPS & MetMalaysia IoT',
    'System / Sensor Bot',
    'Active',
    'Continuous'
);


-- ============================================================
-- 2. incidents (2026 Active + 2025 Historical)
-- id: internal UUID for FK relations
-- display_id: clean public identifier (INC-YYYY-NNN)
-- verified_at: populated when status is Verified/Responding/Resolved
-- ============================================================
INSERT INTO incidents (
    id, display_id, title, type, location, state, district, postcode,
    lat, lng, severity, disaster_level, occurred_at, source, status,
    affected_population, casualties_count, infrastructure_damage,
    accessibility_score, weather_condition, description,
    reporter_contact, verified_by, verified_at, ai_priority_score
) VALUES
-- 2026 Active Incidents
(
    'inc-2026-0001-8b3d-4c71-9e12-a1b2c3d4e001',
    'INC-2026-001',
    'Severe River Flooding - Sungai Kelantan Overflow',
    'Flood',
    'Kota Bharu & Pasir Mas',
    'Kelantan', 'Kota Bharu', '15000',
    6.125400, 102.238100,
    'Critical', 'Level 3: Federal',
    '2026-08-01 21:15:00+08',
    'JPS Water Sensor', 'Responding',
    34500, 2, 'Severe',
    35, 'Heavy Monsoon Rain (85mm/hr)',
    'Sungai Kelantan water level breached Danger Stage (11.20m). Major arterial roads inundated up to 1.8 meters. Power grid isolated for safety.',
    '+609-7412000 (JPS Kelantan Telemetry)',
    'NADMA Operations Officer (Dato'' Rosli)',
    '2026-08-01 21:22:00+08',
    94.5
),
(
    'inc-2026-0002-8b3d-4c71-9e12-a1b2c3d4e002',
    'INC-2026-002',
    'Flash Flood & River Inundation - Sungai Pahang',
    'Flash Flood',
    'Temerloh Town & Mentakab',
    'Pahang', 'Temerloh', '28000',
    3.448200, 102.417600,
    'High', 'Level 2: State',
    '2026-08-01 19:40:00+08',
    'APM Patrol', 'Verified',
    14200, 0, 'Moderate',
    58, 'Continuous Moderate Rain',
    'Water levels rising steadily near Temerloh Market square. 1,200 households cut off from main access road. Relief centers activated.',
    '+609-2961234',
    'State Disaster Committee Pahang',
    '2026-08-01 19:55:00+08',
    82.0
),
(
    'inc-2026-0003-8b3d-4c71-9e12-a1b2c3d4e003',
    'INC-2026-003',
    'Hillside Slope Failure & Landslide',
    'Landslide',
    'Batu 14, Hulu Langat',
    'Selangor', 'Hulu Langat', '43100',
    3.109800, 101.795200,
    'High', 'Level 2: State',
    '2026-08-01 22:05:00+08',
    'Citizen Report', 'Responding',
    680, 1, 'Severe',
    20, 'Thunderstorm & Gusts',
    'Soil collapse triggered by prolonged rain blocked Jalan Hulu Langat. 4 vehicles trapped under debris. SMART unit deployed.',
    '+6012-3456789',
    'BOMBA Hulu Langat Station Commander',
    '2026-08-01 22:20:00+08',
    88.5
),
(
    'inc-2026-0004-8b3d-4c71-9e12-a1b2c3d4e004',
    'INC-2026-004',
    'Monsoon Inundation - Sungai Muar Basin',
    'Flood',
    'Segamat & Kampung Jawa',
    'Johor', 'Segamat', '85000',
    2.506400, 102.815800,
    'Medium', 'Level 1: District',
    '2026-08-01 18:20:00+08',
    'MetMalaysia Radar', 'Verified',
    4100, 0, 'Minor',
    75, 'Light Rain',
    'Low-lying agricultural areas inundated. 450 victims evacuated to SK Kampung Jawa shelter.',
    '+607-9312222',
    'District Officer Segamat',
    '2026-08-01 18:45:00+08',
    61.2
),
(
    'inc-2026-0005-8b3d-4c71-9e12-a1b2c3d4e005',
    'INC-2026-005',
    'Slope Movement Threat Near Village',
    'Landslide',
    'Ranau Foothills, Kundasang',
    'Sabah', 'Ranau', '89308',
    5.953100, 116.664200,
    'Medium', 'Level 1: District',
    '2026-08-01 15:10:00+08',
    'Citizen Report', 'Unverified',
    320, 0, 'Minor',
    65, 'Misty Cloud & Light Drizzle',
    'Local residents reported deep soil cracks along hillside road. Precautionary assessment required by JKR Geotechnical team.',
    '+6019-8877665 (Jonas Sepinggi)',
    NULL,
    NULL,
    54.0
),
-- 2025 Historical Dataset (all Resolved)
(
    'inc-2025-0101-7a2e-4d51-8f11-b1c2d3e4f101',
    'INC-2025-001',
    'Northeast Monsoon Wave 1 - Kota Bharu Inundation',
    'Flood',
    'Kota Bharu Sub-district',
    'Kelantan', 'Kota Bharu', '15050',
    6.120000, 102.240000,
    'High', 'Level 2: State',
    '2025-01-12 08:30:00+08',
    'JPS Water Sensor', 'Resolved',
    18200, 0, 'Moderate',
    60, 'Heavy Rain',
    'First monsoon wave of 2025 causing overflow along Sungai Pengkalan Chepa. All relief camps cleared within 5 days.',
    '+609-7412000', 'NADMA Operations Room', '2025-01-12 10:00:00+08', 76.0
),
(
    'inc-2025-0201-7a2e-4d51-8f11-b1c2d3e4f102',
    'INC-2025-002',
    'Flash Flood Following Intense Downpour',
    'Flash Flood',
    'Kuantan Coastal Zone',
    'Pahang', 'Kuantan', '25000',
    3.807700, 103.326000,
    'Medium', 'Level 1: District',
    '2025-02-18 14:15:00+08',
    'APM Patrol', 'Resolved',
    3100, 0, 'Minor',
    80, 'Thunderstorm',
    'Localized urban flash flooding along Jalan Beserah. Subsided within 4 hours.',
    '+609-5121111', 'APM Kuantan', '2025-02-18 15:00:00+08', 58.0
),
(
    'inc-2025-0301-7a2e-4d51-8f11-b1c2d3e4f103',
    'INC-2025-003',
    'Peatland Forest Fire Outbreak',
    'Forest Fire',
    'Kuala Langat South Reserve',
    'Selangor', 'Kuala Langat', '42700',
    2.812000, 101.551000,
    'High', 'Level 2: State',
    '2025-03-24 11:00:00+08',
    'MetMalaysia Radar', 'Resolved',
    1200, 0, 'Moderate',
    70, 'Dry & Hot 36C',
    'Subsurface peat fire covering 45 hectares. Extinguished via water bombing and deep-tube wells over 6 days.',
    '+603-31872222', 'BOMBA Selangor', '2025-03-24 13:30:00+08', 79.5
),
(
    'inc-2025-0401-7a2e-4d51-8f11-b1c2d3e4f104',
    'INC-2025-004',
    'Severe Squall Line Storm & Roof Destruction',
    'Severe Storm',
    'Batu Pahat Coastal Strip',
    'Johor', 'Batu Pahat', '83000',
    1.854800, 102.932500,
    'Medium', 'Level 1: District',
    '2025-04-14 17:45:00+08',
    'Citizen Report', 'Resolved',
    850, 0, 'Minor',
    85, 'Squall Line Gusts 75km/h',
    'Strong winds unroofed 32 residential houses and uprooted roadside trees along federal route.',
    '+607-4341000', 'APM Batu Pahat', '2025-04-14 18:30:00+08', 52.0
),
(
    'inc-2025-0501-7a2e-4d51-8f11-b1c2d3e4f105',
    'INC-2025-005',
    'Hill Slope Slip Along Mountain Pass',
    'Landslide',
    'Tamparuli Hill Road',
    'Sabah', 'Tuaran', '89250',
    6.134000, 116.271000,
    'Medium', 'Level 1: District',
    '2025-05-20 09:20:00+08',
    'Citizen Report', 'Resolved',
    420, 0, 'Minor',
    65, 'Continuous Drizzle',
    'Minor debris flow blocking one lane. Cleared by JKR road maintenance concessionaire.',
    '+6088-782222', 'JKR Sabah', '2025-05-20 11:00:00+08', 48.0
),
(
    'inc-2025-0601-7a2e-4d51-8f11-b1c2d3e4f106',
    'INC-2025-006',
    'Tropical Depression Storm - Coastal Surge',
    'Severe Storm',
    'Kemaman Fishing Village',
    'Terengganu', 'Kemaman', '24000',
    4.238000, 103.421000,
    'Medium', 'Level 1: District',
    '2025-06-11 20:30:00+08',
    'MetMalaysia Radar', 'Resolved',
    1600, 0, 'Minor',
    78, 'Strong Winds & Sea Surge',
    'High tide combined with squall winds flooded 40 coastal fishing shacks. Evacuees sheltered at Balai Raya.',
    '+609-8591234', 'APM Kemaman', '2025-06-11 22:00:00+08', 55.0
),
(
    'inc-2025-0701-7a2e-4d51-8f11-b1c2d3e4f107',
    'INC-2025-007',
    'River Basin Surge Following Heavy Rain',
    'Flood',
    'Bau Sub-District Lowlands',
    'Sarawak', 'Kuching', '94000',
    1.417000, 110.155000,
    'Medium', 'Level 1: District',
    '2025-07-19 16:10:00+08',
    'JPS Water Sensor', 'Resolved',
    2400, 0, 'Minor',
    70, 'Monsoon Downpour',
    'Sungai Sarawak Kanan rose above alert level. Precautionary evacuation executed smoothly.',
    '+6082-763100', 'State Disaster Committee Sarawak', '2025-07-19 18:00:00+08', 60.0
),
(
    'inc-2025-0801-7a2e-4d51-8f11-b1c2d3e4f108',
    'INC-2025-008',
    'Urban Flash Flood - George Town Heritage Sector',
    'Flash Flood',
    'Jalan P. Ramlee & Jalan Masjid Negeri',
    'Penang', 'Timur Laut', '10460',
    5.414000, 100.312000,
    'High', 'Level 2: State',
    '2025-08-15 18:30:00+08',
    'APM Patrol', 'Resolved',
    6200, 0, 'Moderate',
    65, 'Torrential Rain (95mm in 2 hours)',
    'Drainage bottleneck caused 0.8m ponding in heritage buffer zone. Water pumps deployed at Sungai Pinang.',
    '+604-2221000', 'BOMBA Pulau Pinang', '2025-08-15 19:30:00+08', 74.0
),
(
    'inc-2025-0901-7a2e-4d51-8f11-b1c2d3e4f109',
    'INC-2025-009',
    'Agricultural Plain Flash Inundation',
    'Flash Flood',
    'Kubang Pasu Rice Fields',
    'Kedah', 'Kubang Pasu', '06000',
    6.302000, 100.418000,
    'Medium', 'Level 1: District',
    '2025-09-22 13:40:00+08',
    'Citizen Report', 'Resolved',
    2100, 0, 'Minor',
    80, 'Inter-monsoon Thunderstorm',
    'Farmland inundation. Controlled drainage sluice gates opened by MADA authority.',
    '+604-9171234', 'MADA Command', '2025-09-22 15:00:00+08', 51.0
),
(
    'inc-2025-1001-7a2e-4d51-8f11-b1c2d3e4f110',
    'INC-2025-010',
    'Limestone Hillside Debris Slide',
    'Landslide',
    'Gunung Cheroh Foothills',
    'Perak', 'Kinta', '30000',
    4.605000, 101.090000,
    'High', 'Level 2: State',
    '2025-10-28 07:15:00+08',
    'Citizen Report', 'Resolved',
    950, 0, 'Moderate',
    55, 'Prolonged Rainfall',
    'Rockfall and soil slide near residential perimeter. 180 residents relocated to community hall for 48 hours.',
    '+605-2451000', 'BOMBA Perak', '2025-10-28 09:00:00+08', 77.0
),
(
    'inc-2025-1101-7a2e-4d51-8f11-b1c2d3e4f111',
    'INC-2025-011',
    'Major Basin Overflow - Sungai Pahang Upper Reach',
    'Flood',
    'Maran & Lubuk Paku',
    'Pahang', 'Maran', '26500',
    3.585000, 102.773000,
    'High', 'Level 2: State',
    '2025-11-16 22:00:00+08',
    'JPS Water Sensor', 'Resolved',
    11400, 0, 'Moderate',
    50, 'Continuous Heavy Downpour',
    'Widespread inundation of low-lying settlements along Sungai Pahang. 12 shelters operated for 8 days.',
    '+609-4771122', 'NADMA Pahang', '2025-11-16 23:30:00+08', 83.0
),
(
    'inc-2025-1201-7a2e-4d51-8f11-b1c2d3e4f112',
    'INC-2025-012',
    'Catastrophic Northeast Monsoon - Kuala Krai Flood',
    'Flood',
    'Kuala Krai & Manek Urai',
    'Kelantan', 'Kuala Krai', '18000',
    5.533300, 102.199900,
    'Critical', 'Level 3: Federal',
    '2025-12-18 09:30:00+08',
    'JPS Water Sensor', 'Resolved',
    28500, 1, 'Severe',
    30, 'Monsoon Surge (120mm/day)',
    'Peak monsoon wave of 2025. Water levels exceeded danger threshold by 2.4 meters. Full inter-agency mobilization executed.',
    '+609-7412000', 'NADMA Archive Lead', '2025-12-18 11:00:00+08', 96.0
);


-- ============================================================
-- 3. map_pois
-- ============================================================
INSERT INTO map_pois (id, name, category, lat, lng, status, capacity_current, capacity_max, details, contact) VALUES
(
    'poi-9a1b2c3d-0001-4e82-bf11-c1d2e3f4a001',
    'Hospital Universiti Sains Malaysia (HUSM)',
    'Hospital',
    6.108400, 102.287200,
    'Operational', 410, 500,
    'Trauma & Emergency Unit on High Alert. 12 ICUs reserved for disaster victims.',
    '+609-7673000'
),
(
    'poi-9a1b2c3d-0002-4e82-bf11-c1d2e3f4a002',
    'Dewan Jubli Perak Evacuation Shelter',
    'Shelter',
    6.130200, 102.241500,
    'Near Capacity', 850, 1000,
    'Equipped with medical bay, JKM food distribution center, and clean water tankers.',
    '+609-7441234'
),
(
    'poi-9a1b2c3d-0003-4e82-bf11-c1d2e3f4a003',
    'SMART Team Heavy Rescue Staging Post',
    'Rescue Team',
    6.141500, 102.254000,
    'Active', NULL, NULL,
    'Deploying amphibious assault boats and search dogs to flood sectors.',
    'SMART Base Op Centre'
),
(
    'poi-9a1b2c3d-0004-4e82-bf11-c1d2e3f4a004',
    'SK Temerloh Disaster Relief Center',
    'School',
    3.451000, 102.421000,
    'Operational', 320, 600,
    'Primary evacuation shelter for Temerloh North district.',
    '+609-2961122'
),
(
    'poi-9a1b2c3d-0005-4e82-bf11-c1d2e3f4a005',
    'TNB Main Substation Kota Bharu East',
    'Utility',
    6.118000, 102.261000,
    'Damaged', NULL, NULL,
    'Submerged under 1.2m water. Emergency generator fallback active.',
    'TNB Careline 15454'
),
(
    'poi-9a1b2c3d-0006-4e82-bf11-c1d2e3f4a006',
    'Jalan Hulu Langat B14 Closure',
    'Road Closure',
    3.109500, 101.794800,
    'Damaged', NULL, NULL,
    'Total road block due to 4,000 cu.m soil slide. Heavy machinery clearing.',
    'JKR Disaster Hotline'
);


-- ============================================================
-- ============================================================
-- 4. warehouses
-- ============================================================
INSERT INTO warehouses (
    id, name, state, district, full_address, lat, lng, contact_number, capacity_status
) VALUES
(
    'wh-1a2b3c4d-0001-4e82-bf11-c1d2e3f4a001',
    'NADMA Central Depot Subang',
    'Selangor', 'Petaling',
    'Subang Logistics Complex, Selangor',
    3.131900, 101.558000,
    '+603-78461234',
    'Operational'
),
(
    'wh-1a2b3c4d-0002-4e82-bf11-c1d2e3f4a002',
    'APM Regional Logistics Kuantan',
    'Pahang', 'Kuantan',
    'APM Logistics Base, Indera Mahkota, Kuantan, Pahang',
    3.816800, 103.331700,
    '+609-5731234',
    'Operational'
),
(
    'wh-1a2b3c4d-0003-4e82-bf11-c1d2e3f4a003',
    'BOMBA Regional Base Machang',
    'Kelantan', 'Machang',
    'BOMBA Tactical Station, Machang, Kelantan',
    5.766700, 102.216700,
    '+609-9751234',
    'Operational'
),
(
    'wh-1a2b3c4d-0004-4e82-bf11-c1d2e3f4a004',
    'Ministry of Health Depot Sepang',
    'Selangor', 'Sepang',
    'KKM Central Medical Logistics, Sepang, Selangor',
    2.756100, 101.706100,
    '+603-87061234',
    'Operational'
),
(
    'wh-1a2b3c4d-0005-4e82-bf11-c1d2e3f4a005',
    'JKM Warehouse Kota Bharu',
    'Kelantan', 'Kota Bharu',
    'JKM Disaster Relief Depot, Pengkalan Chepa, Kota Bharu',
    6.166700, 102.283300,
    '+609-7741234',
    'Operational'
);


-- ============================================================
-- 5. resource_items
-- display_id: public-facing resource code (RES-001)
-- ============================================================
INSERT INTO resource_items (id, display_id, name, category, unit, stock_level, min_threshold, warehouse_id, status) VALUES
(
    'res-3e4f5a6b-0001-4b71-9c82-d1e2f3a4b001',
    'RES-001',
    'Ready-to-Eat Emergency Food Packs (Retort)',
    'Food',
    'boxes (24 meals)',
    4500, 1000,
    'wh-1a2b3c4d-0001-4e82-bf11-c1d2e3f4a001',
    'Sufficient'
),
(
    'res-3e4f5a6b-0002-4b71-9c82-d1e2f3a4b002',
    'RES-002',
    'Portable Water Purification Units (High-Capacity)',
    'Emergency supplies',
    'units',
    18, 15,
    'wh-1a2b3c4d-0002-4e82-bf11-c1d2e3f4a002',
    'Low Stock'
),
(
    'res-3e4f5a6b-0003-4b71-9c82-d1e2f3a4b003',
    'RES-003',
    'Inflatable Evacuation Rescue Boats (Engine 40HP)',
    'Vehicles',
    'vessels',
    8, 12,
    'wh-1a2b3c4d-0003-4e82-bf11-c1d2e3f4a003',
    'Critical'
),
(
    'res-3e4f5a6b-0004-4b71-9c82-d1e2f3a4b004',
    'RES-004',
    'Disaster Medical Trauma Kits',
    'Medical supplies',
    'kits',
    320, 100,
    'wh-1a2b3c4d-0004-4e82-bf11-c1d2e3f4a004',
    'Sufficient'
),
(
    'res-3e4f5a6b-0005-4b71-9c82-d1e2f3a4b005',
    'RES-005',
    'Emergency Folding Beds (Canvas)',
    'Emergency supplies',
    'units',
    1200, 500,
    'wh-1a2b3c4d-0005-4e82-bf11-c1d2e3f4a005',
    'Sufficient'
);


-- ============================================================
-- 6. rescue_teams
-- display_id: public-facing team code (TEAM-001)
-- ============================================================
INSERT INTO rescue_teams (
    id, display_id, name, agency, personnel_count, vehicles, equipment,
    current_location, lat, lng, status,
    assigned_incident_id, contact_number, commander
) VALUES
(
    'team-1a2b3c4d-0001-4f91-8e72-a1b2c3d4e001',
    'TEAM-001',
    'SMART Alpha Disaster Strike Force',
    'SMART', 35,
    ARRAY['Amphibious Vehicle x2', 'Rescue Boat x4', 'K9 Unit'],
    ARRAY['Drone Thermal', 'VHF Radios', 'PFD Lifevests', 'Hydraulic Cutters'],
    'Kota Bharu Staging Ground',
    6.128000, 102.242000,
    'Deployed', 'inc-2026-0001-8b3d-4c71-9e12-a1b2c3d4e001',
    '+60-12-998 8111',
    'Commander Azmi Yusof (SMART)'
),
(
    'team-1a2b3c4d-0002-4f91-8e72-a1b2c3d4e002',
    'TEAM-002',
    'BOMBA Water Rescue Unit (PPDA)',
    'BOMBA', 24,
    ARRAY['Water Rescue Truck x3', 'Inflatable Boat x6'],
    ARRAY['Diving Gear', 'Sonar Detector', 'Life Rafts', 'Searchlights'],
    'Temerloh River Sector 2',
    3.449000, 102.418000,
    'Deployed', 'inc-2026-0002-8b3d-4c71-9e12-a1b2c3d4e002',
    '+60-19-332 2110',
    'Officer Ridzuan Ahmad (BOMBA)'
),
(
    'team-1a2b3c4d-0003-4f91-8e72-a1b2c3d4e003',
    'TEAM-003',
    'APM Rapid Logistics Response Team',
    'APM', 40,
    ARRAY['4x4 Offroad Truck x6', 'Medical Ambulance x2'],
    ARRAY['Chainsaws', 'Emergency Generators', 'High-Lift Jacks', 'Trauma Bags'],
    'Segamat Sub-Base',
    2.508000, 102.817000,
    'Available', NULL,
    '+60-13-776 6554',
    'Captain Nurul Ain (APM)'
),
(
    'team-1a2b3c4d-0004-4f91-8e72-a1b2c3d4e004',
    'TEAM-004',
    'PDRM Public Order & Marine Unit',
    'PDRM', 50,
    ARRAY['Patrol Craft x3', 'Tactical Truck x4'],
    ARRAY['Night Vision Goggles', 'Marine Radio Comms', 'Rescue Buoys'],
    'Kota Bharu Command HQ',
    6.121000, 102.235000,
    'Deployed', 'inc-2026-0001-8b3d-4c71-9e12-a1b2c3d4e001',
    '+60-9-745 5222',
    'Supt. Hairul Nizam (PDRM)'
),
(
    'team-1a2b3c4d-0005-4f91-8e72-a1b2c3d4e005',
    'TEAM-005',
    'ATM 10 Brigade Royal Malay Regiment',
    'ATM', 120,
    ARRAY['Military Truck 3-Ton x10', 'Helicopter EC725 x1'],
    ARRAY['Satellite Comms', 'Heavy Winch Sets', 'Field Kitchen Kits', 'Search Drones'],
    'Hulu Langat Landslide Sector',
    3.109000, 101.796000,
    'Deployed', 'inc-2026-0003-8b3d-4c71-9e12-a1b2c3d4e003',
    '+60-3-9051 2345',
    'Lt. Kol. Faizal Hashim (ATM)'
);


-- ============================================================
-- 7. missions
-- display_id: public-facing mission code (MIS-2026-NNN)
-- ============================================================
INSERT INTO missions (
    id, display_id, title, incident_id, incident_location,
    assigned_team_id, team_name, agency,
    priority, status, assigned_time, estimated_completion, objective
) VALUES
(
    'mis-5a6b7c8d-0001-4e92-bf11-c1d2e3f4a001',
    'MIS-2026-001',
    'Mass Evacuation of Kampung Sireh Residents',
    'inc-2026-0001-8b3d-4c71-9e12-a1b2c3d4e001', 'Kampung Sireh, Kota Bharu',
    'team-1a2b3c4d-0001-4f91-8e72-a1b2c3d4e001', 'SMART Alpha Disaster Strike Force', 'SMART',
    'Critical', 'In Progress',
    '2026-08-01 21:45:00+08',
    '2026-08-02 04:00:00+08',
    'Evacuate 350 stranded villagers via boats to Dewan Jubli Perak shelter.'
),
(
    'mis-5a6b7c8d-0002-4e92-bf11-c1d2e3f4a002',
    'MIS-2026-002',
    'Search & Rescue at Hulu Langat Landslide',
    'inc-2026-0003-8b3d-4c71-9e12-a1b2c3d4e003', 'Batu 14, Hulu Langat',
    'team-1a2b3c4d-0005-4f91-8e72-a1b2c3d4e005', 'ATM 10 Brigade Royal Malay Regiment', 'ATM',
    'High', 'In Progress',
    '2026-08-01 22:30:00+08',
    '2026-08-02 06:00:00+08',
    'Clear landslide debris, locate trapped vehicles, and secure slope perimeter.'
),
(
    'mis-5a6b7c8d-0003-4e92-bf11-c1d2e3f4a003',
    'MIS-2026-003',
    'Temerloh Riverbank Patrol & Barrier Setup',
    'inc-2026-0002-8b3d-4c71-9e12-a1b2c3d4e002', 'Temerloh Town Center',
    'team-1a2b3c4d-0002-4f91-8e72-a1b2c3d4e002', 'BOMBA Water Rescue Unit (PPDA)', 'BOMBA',
    'High', 'In Progress',
    '2026-08-01 20:15:00+08',
    '2026-08-02 02:00:00+08',
    'Assist JKM in relocating elderly citizens and monitor flood barrier stability.'
);


-- ============================================================
-- 8. resource_requests
-- request_id: public clean identifier (REQ-2026-NNN)
-- id: internal UUID used for API routing
-- ============================================================
INSERT INTO resource_requests (
    id, request_id, request_user_id, agency, district,
    resource_category, resource_item_id, item_requested,
    quantity_requested, unit, urgency, status,
    timestamp, justification, approved_by_user_id, rejection_reason
) VALUES
(
    'req-7a8b9c0d-0001-4f11-ae22-b1c2d3e4f001', 'REQ-2026-001',
    'usr-8f3e1b2a-0004-4c91-9a72-f1d2e3a4b504',
    'JKM Kelantan', 'Kota Bharu',
    'Food', 'res-3e4f5a6b-0001-4b71-9c82-d1e2f3a4b001',
    'Ready-to-Eat Emergency Food Packs (Retort)',
    1500, 'boxes',
    'Critical', 'Pending Approval',
    '2026-08-01 22:10:00+08',
    'Depot stock at Dewan Jubli Perak shelter depleted due to influx of 850 evacuees.',
    NULL, NULL
),
(
    'req-7a8b9c0d-0002-4f11-ae22-b1c2d3e4f002', 'REQ-2026-002',
    'usr-8f3e1b2a-0003-4c91-9a72-f1d2e3a4b503',
    'APM', 'Temerloh',
    'Vehicles', 'res-3e4f5a6b-0003-4b71-9c82-d1e2f3a4b003',
    'Inflatable Evacuation Rescue Boats (Engine 40HP)',
    4, 'vessels',
    'High', 'Approved',
    '2026-08-01 20:45:00+08',
    'Required for deep water rescue operations in flooded residential zones.',
    'usr-8f3e1b2a-0004-4c91-9a72-f1d2e3a4b504', NULL
),
(
    'req-7a8b9c0d-0003-4f11-ae22-b1c2d3e4f003', 'REQ-2026-003',
    'usr-8f3e1b2a-0002-4c91-9a72-f1d2e3a4b502',
    'KKM', 'Hulu Langat',
    'Medical supplies', 'res-3e4f5a6b-0004-4b71-9c82-d1e2f3a4b004',
    'Disaster Medical Trauma Kits',
    50, 'kits',
    'High', 'Dispatched',
    '2026-08-01 21:00:00+08',
    'Staging point emergency clinic setup near landslide site.',
    'usr-8f3e1b2a-0004-4c91-9a72-f1d2e3a4b504', NULL
);


-- ============================================================
-- 8. announcements
-- ============================================================
INSERT INTO announcements (
    id, title, category, target_state, target_districts,
    severity, content, channels, issued_by, timestamp, active
) VALUES
(
    'ann-2a3b4c5d-0001-4f81-9e72-d1e2f3a4b001',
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
    'ann-2a3b4c5d-0002-4f81-9e72-d1e2f3a4b002',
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
-- 9. incident_logs
-- ============================================================
INSERT INTO incident_logs (incident_id, actor, action, detail, logged_at) VALUES
(
    'inc-2026-0001-8b3d-4c71-9e12-a1b2c3d4e001',
    'JPS Telemetry Alert System',
    'Incident Created',
    'Automated danger threshold trigger: Water level at Tangga Krai exceeded 11.20m.',
    '2026-08-01 21:15:00+08'
),
(
    'inc-2026-0001-8b3d-4c71-9e12-a1b2c3d4e001',
    'Dato'' Ir. Ahmad Rosli (NADMA)',
    'Incident Verified',
    'Ground verification confirmed with APM Kota Bharu. Severity designated as Critical Level 3.',
    '2026-08-01 21:22:00+08'
),
(
    'inc-2026-0001-8b3d-4c71-9e12-a1b2c3d4e001',
    'Commander Azmi Yusof (SMART)',
    'Team Deployed',
    'SMART Alpha Storm Team deployed with 4 amphibious rescue craft to Pasir Mas sector.',
    '2026-08-01 21:35:00+08'
),
(
    'inc-2026-0001-8b3d-4c71-9e12-a1b2c3d4e001',
    'Encik Ismail Ibrahim (Logistics)',
    'Resource Request Created',
    'Emergency requisition REQ-2026-001 for 1,500 food packs dispatched from Kota Bharu depot.',
    '2026-08-01 22:10:00+08'
),
(
    'inc-2026-0002-8b3d-4c71-9e12-a1b2c3d4e002',
    'APM Patrol Officer',
    'Incident Created',
    'Patrol unit reported rapid water rise in Temerloh Market square cutting off 1,200 households.',
    '2026-08-01 19:40:00+08'
),
(
    'inc-2026-0002-8b3d-4c71-9e12-a1b2c3d4e002',
    'State Disaster Committee Pahang',
    'Incident Verified',
    'Field report cross-validated. Evacuation shelters SK Temerloh and Dewan Jubli activated.',
    '2026-08-01 19:55:00+08'
),
(
    'inc-2026-0003-8b3d-4c71-9e12-a1b2c3d4e003',
    'PDRM Hulu Langat',
    'Incident Created',
    'Emergency 999 call received regarding slope failure at Batu 14 trapping 4 civilian vehicles.',
    '2026-08-01 20:10:00+08'
),
(
    'inc-2026-0003-8b3d-4c71-9e12-a1b2c3d4e003',
    'JKR Disaster Engineering Unit',
    'Incident Verified',
    'Slope geotechnical assessment confirmed active soil movement. Road closed immediately.',
    '2026-08-01 20:25:00+08'
);


-- ============================================================
-- 10. ai_recommendations
-- ============================================================
INSERT INTO ai_recommendations (
    id, entity_type, entity_id, action_text, rationale,
    confidence, risk_level, stream_status, model_used, is_active, generated_at
) VALUES
(
    'rec-4a5b6c7d-0001-4e82-af11-c1d2e3f4a001',
    'team',
    'team-1a2b3c4d-0001-4f91-8e72-a1b2c3d4e001',
    'Deploy specialized shallow-draft swiftwater craft to Section 4B. Prioritize rooftop extractions before nightfall.',
    'Water levels at Pasir Mas are cresting at +0.15m/hr. Current team composition (35 personnel) matches hydrological risk profile.',
    94,
    'Critical',
    'complete',
    'rule-based-v1',
    TRUE,
    '2026-08-01 21:30:00+08'
),
(
    'rec-4a5b6c7d-0002-4e82-af11-c1d2e3f4a002',
    'team',
    'team-1a2b3c4d-0002-4f91-8e72-a1b2c3d4e002',
    'Establish boat staging point at Jalan Tengku Ismail. Coordinate with APM for civilian shuttle to SK Temerloh.',
    'Access via main bridge is cut off; downstream current velocity is moderate (1.8m/s). Team has 6 inflatable rescue vessels.',
    88,
    'High',
    'complete',
    'rule-based-v1',
    TRUE,
    '2026-08-01 20:15:00+08'
),
(
    'rec-4a5b6c7d-0003-4e82-af11-c1d2e3f4a003',
    'team',
    'team-1a2b3c4d-0003-4f91-8e72-a1b2c3d4e003',
    'Maintain rapid response posture at Segamat sub-base. Pre-stage 4WD convoy along secondary bypass route.',
    'Primary access viable for lightweight high-clearance vehicles. Standby for immediate deployment upon flood escalation.',
    82,
    'Medium',
    'complete',
    'rule-based-v1',
    TRUE,
    '2026-08-01 20:40:00+08'
);

-- ============================================================
-- 11. notifications
-- ============================================================
INSERT INTO notifications (id, title, message, type, category, link, is_read, created_at) VALUES
(
    'notif-2026-0001-8b3d-4c71-9e12-a1b2c3d4e001',
    'CRITICAL: River Danger Level Breached',
    'Sungai Kelantan exceeded danger level (11.20m). Flood response teams deployed to Kota Bharu.',
    'critical',
    'Incident',
    '/situational/incidents',
    false,
    NOW() - INTERVAL '3 minutes'
),
(
    'notif-2026-0002-8b3d-4c71-9e12-a1b2c3d4e002',
    'SAR Evacuation Underway',
    'SMART Strike Force Bravo mobilized for extraction mission at Batu 14 Hulu Langat.',
    'high',
    'Mission',
    '/response/rescue',
    false,
    NOW() - INTERVAL '12 minutes'
),
(
    'notif-2026-0003-8b3d-4c71-9e12-a1b2c3d4e003',
    'Emergency Resupply Requisition',
    'REQ-901: 1,500 food packs awaiting allocation review for Kota Bharu evacuation center.',
    'warning',
    'Resource',
    '/response/resources',
    false,
    NOW() - INTERVAL '25 minutes'
),
(
    'notif-2026-0004-8b3d-4c71-9e12-a1b2c3d4e004',
    'Level 2 State Response Activated',
    'State Disaster Management Committee Pahang activated District Emergency Operations Center.',
    'info',
    'System',
    '/situational/incidents',
    true,
    NOW() - INTERVAL '1 hour'
);


-- ============================================================
-- 12. evacuation_routes
-- AI-recommended evacuation routes surfaced on the mobile disaster map.
-- points stored as JSONB array of {lat,lng} vertices.
-- ============================================================
INSERT INTO evacuation_routes (
    id, name, destination_name, destination_poi_id,
    origin_lat, origin_lng, distance_km, eta_minutes,
    safety_level, recommendation, points, is_active, generated_at
) VALUES
(
    'evac-2026-0001-4e82-bf11-c1d2e3f4a001',
    'Kota Bharu → Dewan Jubli Perak',
    'Dewan Jubli Perak Evacuation Shelter',
    'poi-9a1b2c3d-0002-4e82-bf11-c1d2e3f4a002',
    6.125400, 102.238100, 2.40, 8,
    'Safe',
    'Recommended: stays on elevated Jalan Sultan Yahya Petra, avoiding the inundated riverside stretch of Jalan Post Office Lama.',
    '[{"lat":6.1254,"lng":102.2381},{"lat":6.1281,"lng":102.2398},{"lat":6.1302,"lng":102.2415}]'::jsonb,
    true, NOW() - INTERVAL '9 minutes'
),
(
    'evac-2026-0002-4e82-bf11-c1d2e3f4a002',
    'Kota Bharu → HUSM Trauma Centre',
    'Hospital Universiti Sains Malaysia (HUSM)',
    'poi-9a1b2c3d-0001-4e82-bf11-c1d2e3f4a001',
    6.125400, 102.238100, 6.10, 17,
    'Caution',
    'Alternate medical evacuation route. Minor congestion near Pengkalan Chepa junction; passable but slower during peak outflow.',
    '[{"lat":6.1254,"lng":102.2381},{"lat":6.1180,"lng":102.2620},{"lat":6.1084,"lng":102.2872}]'::jsonb,
    true, NOW() - INTERVAL '9 minutes'
),
(
    'evac-2026-0003-4e82-bf11-c1d2e3f4a003',
    'Temerloh → SK Temerloh Relief Center',
    'SK Temerloh Disaster Relief Center',
    'poi-9a1b2c3d-0004-4e82-bf11-c1d2e3f4a004',
    3.448200, 102.417600, 1.80, 6,
    'Safe',
    'Recommended: shortest safe corridor to the North district shelter; keeps clear of the Sungai Pahang overflow zone near the market square.',
    '[{"lat":3.4482,"lng":102.4176},{"lat":3.4498,"lng":102.4193},{"lat":3.4510,"lng":102.4210}]'::jsonb,
    true, NOW() - INTERVAL '15 minutes'
);


-- ============================================================
-- 13. assistance_requests
-- Sample citizen emergency Rescue / Medical assistance requests.
-- display_id format: SOS-YYYY-NNN
-- ============================================================
INSERT INTO assistance_requests (
    id, display_id, request_type, disaster_type, description,
    location, lat, lng, people_affected, reporter_contact,
    linked_incident_id, status, priority, created_at
) VALUES
(
    'sos-2026-0001-4e82-bf11-c1d2e3f4a001',
    'SOS-2026-001',
    'Rescue', 'Flood',
    'Family of four stranded on the rooftop of a single-storey house as water reaches window level. Elderly member cannot swim.',
    'Kampung Sireh, Kota Bharu, Kelantan',
    6.132000, 102.245000, 4,
    '+60199887766',
    'inc-2026-0001-8b3d-4c71-9e12-a1b2c3d4e001',
    'Dispatched', 'Critical',
    NOW() - INTERVAL '20 minutes'
),
(
    'sos-2026-0002-4e82-bf11-c1d2e3f4a002',
    'SOS-2026-002',
    'Medical Assistance', 'Flood',
    'Diabetic patient at the relief centre has run out of insulin. Requires urgent medical resupply and a paramedic.',
    'Dewan Jubli Perak Evacuation Shelter, Kota Bharu',
    6.130200, 102.241500, 1,
    '+60123344556',
    'inc-2026-0001-8b3d-4c71-9e12-a1b2c3d4e001',
    'Acknowledged', 'High',
    NOW() - INTERVAL '35 minutes'
);


-- NOTE: emergency_contacts is intentionally not seeded — personal emergency
-- contacts are private and stored on-device only (not in the database).

-- ============================================================
-- 14. device_tokens (FCM push registrations)
-- ============================================================
INSERT INTO device_tokens (id, user_id, token, platform, is_active) VALUES
(
    'dt-2026-0001-4e82-bf11-c1d2e3f4a001',
    'usr-8f3e1b2a-0006-4c91-9a72-f1d2e3a4b506',
    'seed-fcm-token-citizen-0006-example',
    'android',
    true
);
