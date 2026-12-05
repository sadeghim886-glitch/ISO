-- Extension to enms_schema.sql: Energy Flow Reference System (PFD / Sankey / balance)

CREATE TYPE flow_node_type AS ENUM ('source','conversion','distribution','process','storage','output','loss');

CREATE TABLE flow_diagram (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  site_id uuid REFERENCES site(id), name text NOT NULL,
  version int NOT NULL DEFAULT 1, state approval_state DEFAULT 'draft'
);

CREATE TABLE flow_node (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  diagram_id uuid NOT NULL REFERENCES flow_diagram(id) ON DELETE CASCADE,
  node_type flow_node_type NOT NULL, label text NOT NULL,
  equipment_id uuid REFERENCES equipment(id), seu_id uuid REFERENCES seu(id),
  loss_meter_id uuid REFERENCES meter(id),      -- optional measured loss
  x real, y real, attributes jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE flow_edge (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  diagram_id uuid NOT NULL REFERENCES flow_diagram(id) ON DELETE CASCADE,
  src_node_id uuid NOT NULL REFERENCES flow_node(id),
  dst_node_id uuid NOT NULL REFERENCES flow_node(id),
  carrier_id int NOT NULL REFERENCES energy_carrier(id),
  meter_id uuid REFERENCES meter(id),           -- measured flow; NULL = estimated
  estimate_method text, uncertainty_pct numeric DEFAULT 2
);

-- Balance per node over a reporting period (kWh): inputs = outputs + losses
CREATE VIEW v_flow_balance AS
WITH flows AS (
  SELECT e.diagram_id, e.src_node_id, e.dst_node_id,
         COALESCE((SELECT sum(r.value) FROM meter_reading r
                   JOIN period p ON r.ts_utc >= p.starts_utc AND r.ts_utc < p.ends_utc
                   WHERE r.meter_id = e.meter_id AND p.label = current_setting('app.period', true)),0) AS kwh
  FROM flow_edge e)
SELECT n.diagram_id, n.id AS node_id, n.label,
       COALESCE((SELECT sum(kwh) FROM flows f WHERE f.dst_node_id = n.id),0) AS in_kwh,
       COALESCE((SELECT sum(kwh) FROM flows f WHERE f.src_node_id = n.id),0) AS out_kwh
FROM flow_node n;

ALTER TABLE flow_diagram ENABLE ROW LEVEL SECURITY;
ALTER TABLE flow_node    ENABLE ROW LEVEL SECURITY;
ALTER TABLE flow_edge    ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON flow_diagram USING (organization_id = current_setting('app.org_id', true)::uuid);
CREATE POLICY tenant_isolation ON flow_node    USING (organization_id = current_setting('app.org_id', true)::uuid);
CREATE POLICY tenant_isolation ON flow_edge    USING (organization_id = current_setting('app.org_id', true)::uuid);

-- ---------- Additions required by the API / PFD editor ----------
ALTER TABLE flow_edge ADD COLUMN IF NOT EXISTS manual_kw numeric;            -- design/estimated flow (kW)
ALTER TABLE flow_node ADD COLUMN IF NOT EXISTS loss_kw_manual numeric;       -- design/estimated loss (kW)
ALTER TABLE flow_node ADD COLUMN IF NOT EXISTS client_key text;              -- editor's node key (round-trip)
CREATE INDEX IF NOT EXISTS flow_node_diagram_idx ON flow_node(diagram_id);
CREATE INDEX IF NOT EXISTS flow_edge_diagram_idx ON flow_edge(diagram_id);

INSERT INTO energy_carrier(code,name,unit_code,kwh_per_unit,co2_kg_per_kwh,is_renewable) VALUES
 ('AIR','Compressed air','kWh',1,0,false),
 ('COOL','Cooling (chilled water)','kWh',1,0,false),
 ('USEFUL','Useful output','kWh',1,0,false)
ON CONFLICT (code) DO NOTHING;
