-- =====================================================================
-- ISO 50001:2018 EnMS — Generic, multi-industry, multi-tenant schema
-- PostgreSQL 15+ / TimescaleDB 2.x
-- Design rules:
--   * Industry-agnostic: carriers, units, variables, SEU types are DATA, not code.
--   * Every tenant table has organization_id + Row-Level Security.
--   * Time stored in UTC; Jalali/local calendars handled at presentation + `period` tables.
--   * Raw readings are append-only; baselines are versioned and immutable once approved.
-- =====================================================================

CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS ltree;

-- ---------- Enumerations ----------
CREATE TYPE quality_flag   AS ENUM ('measured','estimated','filled','suspect','manual');
CREATE TYPE approval_state AS ENUM ('draft','in_review','approved','superseded','rejected');
CREATE TYPE task_state     AS ENUM ('planned','in_progress','done','verified','cancelled');
CREATE TYPE nc_severity    AS ENUM ('observation','minor','major');
CREATE TYPE nc_state       AS ENUM ('open','analysis','action','verification','closed');
CREATE TYPE model_type     AS ENUM ('simple_ratio','linear_regression','multi_regression','piecewise','custom');
CREATE TYPE meter_kind     AS ENUM ('physical','virtual','manual','calculated');
CREATE TYPE var_kind       AS ENUM ('production','weather','operating_hours','occupancy','static','other');

-- ---------- 1. Tenancy & organization ----------
CREATE TABLE organization (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name        text NOT NULL,
  industry    text,                         -- e.g. cement, steel, hospital, hotel, dairy, data_center
  country     char(2) DEFAULT 'IR',
  locale      text DEFAULT 'fa-IR',
  calendar    text DEFAULT 'jalali',        -- jalali | gregorian
  timezone    text DEFAULT 'Asia/Tehran',
  attributes  jsonb NOT NULL DEFAULT '{}',
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE site (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  name text NOT NULL, code text, address text,
  lat numeric(9,6), lon numeric(9,6),
  floor_area_m2 numeric, attributes jsonb NOT NULL DEFAULT '{}',
  UNIQUE (organization_id, code)
);

-- Flexible hierarchy: plant > unit > line > machine (any depth)
CREATE TABLE area (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  site_id uuid NOT NULL REFERENCES site(id),
  parent_id uuid REFERENCES area(id),
  path ltree, name text NOT NULL, area_type text,   -- free label per industry
  attributes jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX ON area USING gist (path);

CREATE TABLE app_user (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  idp_subject text UNIQUE,                 -- Keycloak sub
  full_name text NOT NULL, email text, active boolean DEFAULT true
);
CREATE TABLE role (
  id serial PRIMARY KEY, code text UNIQUE NOT NULL, title text NOT NULL
); -- top_management, energy_manager, energy_team, auditor, operator, viewer
CREATE TABLE user_role (
  user_id uuid REFERENCES app_user(id), role_id int REFERENCES role(id),
  site_id uuid REFERENCES site(id), PRIMARY KEY (user_id, role_id, site_id)
);

-- ---------- 2. Catalogs (industry-neutral) ----------
CREATE TABLE unit (
  code text PRIMARY KEY, quantity text NOT NULL,       -- energy, power, volume, mass, temperature...
  to_base numeric NOT NULL DEFAULT 1, base_code text    -- conversion to base unit (kWh for energy)
);
CREATE TABLE energy_carrier (
  id serial PRIMARY KEY, code text UNIQUE NOT NULL, name text NOT NULL,
  unit_code text REFERENCES unit(code),
  kwh_per_unit numeric,                    -- net calorific value / conversion
  co2_kg_per_kwh numeric,                  -- emission factor (overridable per org)
  is_renewable boolean DEFAULT false
);
CREATE TABLE tariff (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  carrier_id int NOT NULL REFERENCES energy_carrier(id),
  name text, valid_from date NOT NULL, valid_to date,
  structure jsonb NOT NULL                 -- tiers, time-of-use, demand charge, currency
);
-- Industry templates: preloaded SEU types, variables, EnPIs, checklists
CREATE TABLE industry_template (
  id serial PRIMARY KEY, industry text NOT NULL, version int DEFAULT 1,
  definition jsonb NOT NULL                -- {seu_types:[], variables:[], enpis:[], audit_checklist:[]}
);

-- ---------- 3. Assets & measurement ----------
CREATE TABLE equipment (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  area_id uuid REFERENCES area(id), name text NOT NULL, equipment_type text,
  manufacturer text, model text, rated_power_kw numeric, install_date date,
  efficiency_rating numeric, status text DEFAULT 'active',
  attributes jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE meter (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  area_id uuid REFERENCES area(id), equipment_id uuid REFERENCES equipment(id),
  parent_meter_id uuid REFERENCES meter(id),           -- metering tree (main > sub)
  carrier_id int NOT NULL REFERENCES energy_carrier(id),
  name text NOT NULL, kind meter_kind NOT NULL DEFAULT 'physical',
  unit_code text NOT NULL REFERENCES unit(code),
  multiplier numeric NOT NULL DEFAULT 1,               -- CT/PT or pulse constant
  is_cumulative boolean NOT NULL DEFAULT true,         -- counter vs. interval value
  rollover_value numeric,
  formula text,                                        -- for virtual meters: "M1 - M2 - M3"
  protocol jsonb,                                      -- {type:'modbus', host, unit, register}
  interval_seconds int DEFAULT 900,
  accuracy_class text, calibration_due date, active boolean DEFAULT true
);

CREATE TABLE meter_reading (
  meter_id uuid NOT NULL REFERENCES meter(id),
  ts_utc   timestamptz NOT NULL,
  value    double precision NOT NULL,                  -- consumption in the interval (normalized)
  raw_value double precision,                          -- original counter reading
  quality  quality_flag NOT NULL DEFAULT 'measured',
  source   text, ingested_at timestamptz DEFAULT now(),
  PRIMARY KEY (meter_id, ts_utc)
);
SELECT create_hypertable('meter_reading','ts_utc', chunk_time_interval => interval '7 days');
ALTER TABLE meter_reading SET (timescaledb.compress, timescaledb.compress_segmentby='meter_id');
SELECT add_compression_policy('meter_reading', interval '30 days');

-- Hourly / daily rollups (monthly via local calendar in app or period table)
CREATE MATERIALIZED VIEW meter_hourly WITH (timescaledb.continuous) AS
SELECT meter_id, time_bucket('1 hour', ts_utc) AS ts_utc,
       sum(value) AS value, count(*) AS n,
       count(*) FILTER (WHERE quality IN ('suspect','estimated','filled')) AS n_poor
FROM meter_reading GROUP BY 1,2 WITH NO DATA;
CREATE MATERIALIZED VIEW meter_daily WITH (timescaledb.continuous) AS
SELECT meter_id, time_bucket('1 day', ts_utc) AS ts_utc, sum(value) AS value
FROM meter_reading GROUP BY 1,2 WITH NO DATA;
SELECT add_continuous_aggregate_policy('meter_hourly', interval '3 days', interval '1 hour', interval '1 hour');
SELECT add_continuous_aggregate_policy('meter_daily',  interval '7 days', interval '1 day',  interval '1 day');

-- Reporting calendar (Jalali months, shifts, seasons) — computed once, used for aggregation
CREATE TABLE period (
  id serial PRIMARY KEY, organization_id uuid NOT NULL REFERENCES organization(id),
  calendar text NOT NULL, label text NOT NULL,         -- '1404-03'
  starts_utc timestamptz NOT NULL, ends_utc timestamptz NOT NULL,
  UNIQUE (organization_id, calendar, label)
);

-- Relevant variables (production, degree-days, occupancy, patients, rooms sold ...)
CREATE TABLE relevant_variable (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  code text NOT NULL, name text NOT NULL, kind var_kind NOT NULL,
  unit_code text REFERENCES unit(code), site_id uuid REFERENCES site(id),
  source text, UNIQUE (organization_id, code)
);
CREATE TABLE variable_value (
  variable_id uuid NOT NULL REFERENCES relevant_variable(id),
  ts_utc timestamptz NOT NULL, value double precision NOT NULL,
  quality quality_flag NOT NULL DEFAULT 'manual',
  PRIMARY KEY (variable_id, ts_utc)
);
SELECT create_hypertable('variable_value','ts_utc', chunk_time_interval => interval '90 days');

-- ---------- 4. Planning (clause 6) ----------
CREATE TABLE energy_policy (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  version int NOT NULL, content text NOT NULL, state approval_state DEFAULT 'draft',
  approved_by uuid REFERENCES app_user(id), approved_at timestamptz
);
CREATE TABLE legal_requirement (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  title text NOT NULL, authority text, reference text, applies_to text,
  compliance_status text, evidence_doc_id uuid, next_review date
);
CREATE TABLE energy_review (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  site_id uuid REFERENCES site(id), period_start date NOT NULL, period_end date NOT NULL,
  methodology text, state approval_state DEFAULT 'draft', approved_by uuid REFERENCES app_user(id),
  summary jsonb                              -- consumption by carrier, opportunities
);
CREATE TABLE seu (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  energy_review_id uuid REFERENCES energy_review(id),
  name text NOT NULL, seu_type text, area_id uuid REFERENCES area(id),
  significance_criteria jsonb,               -- {share_pct, potential_savings, ...}
  annual_kwh numeric, share_pct numeric, responsible_id uuid REFERENCES app_user(id),
  operational_criteria text, active boolean DEFAULT true
);
CREATE TABLE seu_meter     (seu_id uuid REFERENCES seu(id), meter_id uuid REFERENCES meter(id), sign smallint DEFAULT 1, PRIMARY KEY(seu_id,meter_id));
CREATE TABLE seu_equipment (seu_id uuid REFERENCES seu(id), equipment_id uuid REFERENCES equipment(id), PRIMARY KEY(seu_id,equipment_id));
CREATE TABLE seu_variable  (seu_id uuid REFERENCES seu(id), variable_id uuid REFERENCES relevant_variable(id), PRIMARY KEY(seu_id,variable_id));

CREATE TABLE improvement_opportunity (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  seu_id uuid REFERENCES seu(id), title text NOT NULL, description text,
  est_saving_kwh numeric, est_cost numeric, payback_years numeric, priority int, state text DEFAULT 'identified'
);

-- Baseline (EnB): versioned, immutable after approval
CREATE TABLE baseline (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  seu_id uuid NOT NULL REFERENCES seu(id), version int NOT NULL,
  period_start timestamptz NOT NULL, period_end timestamptz NOT NULL,
  granularity text NOT NULL DEFAULT 'month',
  model model_type NOT NULL, coefficients jsonb NOT NULL,   -- {intercept, betas:{var:coef}}
  r2 numeric, adj_r2 numeric, rmse numeric, cv_rmse numeric, n_obs int,
  p_values jsonb, state approval_state NOT NULL DEFAULT 'draft',
  approved_by uuid REFERENCES app_user(id), approved_at timestamptz,
  UNIQUE (seu_id, version)
);
CREATE TABLE baseline_adjustment (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  baseline_id uuid NOT NULL REFERENCES baseline(id),
  reason text NOT NULL,                       -- equipment change, scope change, static factor...
  effective_from timestamptz NOT NULL, approved_by uuid REFERENCES app_user(id),
  new_baseline_id uuid REFERENCES baseline(id), evidence_doc_id uuid
);

CREATE TABLE enpi (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  seu_id uuid REFERENCES seu(id), site_id uuid REFERENCES site(id),
  code text NOT NULL, name text NOT NULL, unit_text text,       -- kWh/ton, kWh/m2, kWh/bed-day...
  method text NOT NULL,                       -- ratio | regression | model_diff | custom
  formula text, baseline_id uuid REFERENCES baseline(id),
  target_direction text DEFAULT 'down', alert_threshold_pct numeric,
  UNIQUE (organization_id, code)
);
CREATE TABLE enpi_value (
  enpi_id uuid NOT NULL REFERENCES enpi(id), period_id int NOT NULL REFERENCES period(id),
  actual numeric, expected numeric, deviation numeric, cusum numeric,
  saving_kwh numeric, normalized boolean DEFAULT true, computed_at timestamptz DEFAULT now(),
  PRIMARY KEY (enpi_id, period_id)
);

CREATE TABLE objective (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  title text NOT NULL, description text, owner_id uuid REFERENCES app_user(id),
  valid_from date, valid_to date, state approval_state DEFAULT 'draft'
);
CREATE TABLE target (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  objective_id uuid NOT NULL REFERENCES objective(id),
  enpi_id uuid REFERENCES enpi(id), target_value numeric, target_pct numeric,
  due_date date, status text DEFAULT 'open'
);
CREATE TABLE action_plan (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  target_id uuid REFERENCES target(id), opportunity_id uuid REFERENCES improvement_opportunity(id),
  title text NOT NULL, responsible_id uuid REFERENCES app_user(id),
  budget numeric, expected_saving_kwh numeric, verification_method text,
  start_date date, end_date date, state task_state DEFAULT 'planned'
);
CREATE TABLE action_task (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  action_plan_id uuid NOT NULL REFERENCES action_plan(id),
  title text NOT NULL, assignee_id uuid REFERENCES app_user(id),
  due_date date, state task_state DEFAULT 'planned', completed_at timestamptz,
  actual_cost numeric, verified_saving_kwh numeric
);

-- ---------- 5. Support & operation (clauses 7-8) ----------
CREATE TABLE document (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  code text NOT NULL, title text NOT NULL, doc_type text,     -- procedure, record, policy...
  iso_clause text, owner_id uuid REFERENCES app_user(id), review_cycle_months int DEFAULT 12,
  UNIQUE (organization_id, code)
);
CREATE TABLE document_version (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  document_id uuid NOT NULL REFERENCES document(id),
  version int NOT NULL, storage_key text NOT NULL, checksum text,
  state approval_state DEFAULT 'draft', approved_by uuid REFERENCES app_user(id),
  approved_at timestamptz, change_note text, UNIQUE (document_id, version)
);
CREATE TABLE competence (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  role_title text NOT NULL, required_skills jsonb
);
CREATE TABLE training_record (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  user_id uuid REFERENCES app_user(id), competence_id uuid REFERENCES competence(id),
  title text, provider text, held_on date, valid_until date, evidence_doc_id uuid, effective boolean
);
CREATE TABLE operational_control (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  seu_id uuid REFERENCES seu(id), parameter text NOT NULL,     -- e.g. set-point, load factor
  criterion text, min_value numeric, max_value numeric, procedure_doc_id uuid
);
CREATE TABLE procurement_evaluation (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  item text NOT NULL, kind text,                -- equipment | service | design
  energy_criteria jsonb, lifecycle_cost numeric, decision text, decided_by uuid REFERENCES app_user(id)
);

-- ---------- 6. Performance evaluation & improvement (clauses 9-10) ----------
CREATE TABLE audit (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  title text NOT NULL, audit_type text DEFAULT 'internal', scope text,
  lead_auditor_id uuid REFERENCES app_user(id), planned_on date, held_on date, state text DEFAULT 'planned'
);
CREATE TABLE audit_finding (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  audit_id uuid NOT NULL REFERENCES audit(id),
  iso_clause text, description text NOT NULL, severity nc_severity NOT NULL,
  evidence text, nonconformity_id uuid
);
CREATE TABLE nonconformity (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  source text, description text NOT NULL, severity nc_severity, state nc_state DEFAULT 'open',
  detected_on date DEFAULT current_date, root_cause text, owner_id uuid REFERENCES app_user(id)
);
CREATE TABLE capa (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  nonconformity_id uuid NOT NULL REFERENCES nonconformity(id),
  kind text CHECK (kind IN ('correction','corrective','preventive')),
  description text NOT NULL, responsible_id uuid REFERENCES app_user(id),
  due_date date, done_at timestamptz, effectiveness_checked boolean DEFAULT false, effectiveness_note text
);
CREATE TABLE management_review (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organization(id),
  held_on date NOT NULL, attendees uuid[],
  inputs  jsonb,    -- EnPI status, audit results, legal compliance, previous actions...
  outputs jsonb,    -- decisions: resources, targets, policy changes
  minutes_doc_id uuid
);
CREATE TABLE compliance_evaluation (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  legal_requirement_id uuid NOT NULL REFERENCES legal_requirement(id),
  evaluated_on date NOT NULL, result text, notes text, evaluator_id uuid REFERENCES app_user(id)
);

-- ---------- 7. Cross-cutting ----------
CREATE TABLE audit_log (
  id bigserial PRIMARY KEY, organization_id uuid, user_id uuid,
  action text NOT NULL, entity text NOT NULL, entity_id text,
  before jsonb, after jsonb, ip inet, at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE notification (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL, user_id uuid REFERENCES app_user(id),
  kind text, payload jsonb, channel text DEFAULT 'in_app', read_at timestamptz, created_at timestamptz DEFAULT now()
);
CREATE TABLE attachment (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL, entity text NOT NULL, entity_id uuid NOT NULL,
  storage_key text NOT NULL, filename text, mime text, uploaded_by uuid, uploaded_at timestamptz DEFAULT now()
);
CREATE TABLE alert_rule (          -- deviation, data gap, overload, calibration due
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL, scope text, ref_id uuid, rule jsonb NOT NULL, active boolean DEFAULT true
);

-- ---------- 8. Integrity: immutable approved baselines ----------
CREATE OR REPLACE FUNCTION trg_baseline_immutable() RETURNS trigger AS $$
BEGIN
  IF OLD.state = 'approved' AND
     (NEW.coefficients IS DISTINCT FROM OLD.coefficients OR
      NEW.period_start IS DISTINCT FROM OLD.period_start OR
      NEW.period_end   IS DISTINCT FROM OLD.period_end   OR
      NEW.model        IS DISTINCT FROM OLD.model) THEN
    RAISE EXCEPTION 'Approved baseline % is immutable; create a new version with an adjustment record.', OLD.id;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;
CREATE TRIGGER baseline_immutable BEFORE UPDATE ON baseline
  FOR EACH ROW EXECUTE FUNCTION trg_baseline_immutable();

-- ---------- 9. Row-Level Security (tenant isolation) ----------
-- App sets:  SET app.org_id = '<uuid>'  per connection/transaction.
DO $$
DECLARE t text;
BEGIN
  FOR t IN SELECT table_name FROM information_schema.columns
           WHERE table_schema='public' AND column_name='organization_id'
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format($f$CREATE POLICY tenant_isolation ON %I
      USING (organization_id = current_setting('app.org_id', true)::uuid)$f$, t);
  END LOOP;
END $$;

-- ---------- 10. Useful views ----------
CREATE VIEW v_seu_pareto AS
SELECT s.organization_id, s.id AS seu_id, s.name, s.annual_kwh,
       round(100*s.annual_kwh/NULLIF(sum(s.annual_kwh) OVER (PARTITION BY s.organization_id),0),1) AS share_pct,
       round(100*sum(s.annual_kwh) OVER (PARTITION BY s.organization_id ORDER BY s.annual_kwh DESC)
             /NULLIF(sum(s.annual_kwh) OVER (PARTITION BY s.organization_id),0),1) AS cumulative_pct
FROM seu s WHERE s.active;

CREATE VIEW v_traceability AS     -- audit trail: SEU > EnPI > target > action > verified saving
SELECT s.name AS seu, e.code AS enpi, o.title AS objective, ap.title AS action,
       ap.expected_saving_kwh, sum(t.verified_saving_kwh) AS verified_saving_kwh
FROM seu s
LEFT JOIN enpi e ON e.seu_id = s.id
LEFT JOIN target tg ON tg.enpi_id = e.id
LEFT JOIN objective o ON o.id = tg.objective_id
LEFT JOIN action_plan ap ON ap.target_id = tg.id
LEFT JOIN action_task t ON t.action_plan_id = ap.id
GROUP BY 1,2,3,4,5;

-- ---------- 11. Seed data ----------
INSERT INTO unit(code,quantity,to_base,base_code) VALUES
 ('kWh','energy',1,'kWh'),('MWh','energy',1000,'kWh'),('GJ','energy',277.778,'kWh'),
 ('kW','power',1,'kW'),('m3','volume',1,'m3'),('L','volume',0.001,'m3'),
 ('kg','mass',1,'kg'),('ton','mass',1000,'kg'),('degC','temperature',1,'degC');

INSERT INTO energy_carrier(code,name,unit_code,kwh_per_unit,co2_kg_per_kwh,is_renewable) VALUES
 ('ELEC','Electricity','kWh',1,0.55,false),
 ('NG','Natural gas','m3',9.5,0.202,false),
 ('DIESEL','Diesel','L',10.0,0.267,false),
 ('LPG','LPG','kg',12.8,0.23,false),
 ('STEAM','Steam','kg',0.75,0.2,false),
 ('SOLAR','Solar PV','kWh',1,0,true);

INSERT INTO role(code,title) VALUES
 ('top_management','مدیریت ارشد'),('energy_manager','مدیر انرژی'),('energy_team','تیم انرژی'),
 ('auditor','ممیز داخلی'),('operator','اپراتور'),('viewer','مشاهده‌گر');

INSERT INTO industry_template(industry,definition) VALUES
 ('manufacturing','{"seu_types":["furnace","compressed_air","chiller","motors","lighting"],"variables":["production_ton","operating_hours","ambient_temp"],"enpis":["kWh/ton","Nm3 gas/ton"]}'),
 ('building','{"seu_types":["hvac","lighting","elevators","it_load"],"variables":["hdd","cdd","occupancy","floor_area"],"enpis":["kWh/m2","kWh/occupant"]}'),
 ('hospital','{"seu_types":["hvac","sterilization","laundry","imaging"],"variables":["occupied_beds","hdd","cdd"],"enpis":["kWh/bed-day"]}'),
 ('hotel','{"seu_types":["hvac","hot_water","kitchen","laundry"],"variables":["room_nights","hdd","cdd"],"enpis":["kWh/room-night"]}'),
 ('data_center','{"seu_types":["it_load","cooling","ups"],"variables":["it_kw"],"enpis":["PUE"]}'),
 ('water_utility','{"seu_types":["pumping","aeration","treatment"],"variables":["volume_m3","head_m"],"enpis":["kWh/m3"]}');
