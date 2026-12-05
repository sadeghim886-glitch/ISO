from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://enms_app:enms_app@localhost:5432/enms"
    # Keycloak
    kc_issuer: str = "http://localhost:8080/realms/enms"
    kc_audience: str = "enms-api"
    kc_jwks_url: str = ""                          # optional: internal URL when issuer is not reachable (Docker)
    org_claim: str = "org_id"                      # token claim holding the tenant UUID
    # Development only: skip JWT validation (NEVER enable in production)
    auth_disabled: bool = False
    dev_org_id: str = "00000000-0000-0000-0000-000000000001"
    dev_roles: str = "energy_manager,top_management,auditor"
    # Baseline quality gates (guideline values, adjustable per organization policy)
    min_r2: float = 0.75
    max_cv_rmse: float = 0.15
    max_p_value: float = 0.05


settings = Settings()
