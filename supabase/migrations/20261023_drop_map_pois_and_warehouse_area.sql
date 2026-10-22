-- =============================================================================
-- Migration: 20261023_drop_map_pois_and_warehouse_area
--
-- 1. map_pois: the officer-managed POI table is no longer used. Shelters and
--    hospitals come from live place providers (agent/tools/gis/places.py) for
--    the map, the evacuation planner, hazard evidence and broadcast drafts.
--    evacuation_routes.destination_poi_id (its only FK) goes with it: routes
--    already point at live places, which have no map_pois row.
-- 2. warehouses.administrative_area_id: never read or written by the code
--    (depots use state/district/lat/lng); every row is NULL.
--
-- Run after a backup if you want to keep the old POI rows. Idempotent.
-- =============================================================================

DROP INDEX IF EXISTS idx_evac_routes_destination_poi;
ALTER TABLE evacuation_routes DROP COLUMN IF EXISTS destination_poi_id;

DROP TABLE IF EXISTS map_pois;

DROP INDEX IF EXISTS idx_warehouses_admin_area;
ALTER TABLE warehouses DROP COLUMN IF EXISTS administrative_area_id;
