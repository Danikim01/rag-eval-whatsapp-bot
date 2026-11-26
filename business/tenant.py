import os
import tomllib
from pathlib import Path

from pydantic import BaseModel, Field

ENV_TENANT = "TENANT"
ENV_TENANTS_DIR = "TENANTS_DIR"
DEFAULT_TENANTS_DIR = Path(__file__).resolve().parent.parent / "tenants"


class TenantNoConfigurado(RuntimeError):
    pass


class Tenant(BaseModel, frozen=True):
    id: str = Field(min_length=1, pattern=r"^[a-z0-9_-]+$")
    nombre: str = Field(min_length=1)
    rubro: str = Field(min_length=1)
    web_url: str = Field(min_length=1)
    contacto_phone: str = Field(pattern=r"^[0-9]{10,15}$")
    identidad: str = Field(min_length=1)
    raiz: Path

    @property
    def data_dir(self) -> Path:
        return self.raiz / "data"

    @property
    def catalogo_csv(self) -> Path:
        return self.data_dir / "catalogo.csv"

    @property
    def negocio_md(self) -> Path:
        return self.data_dir / "negocio.md"

    @property
    def fotos_csv(self) -> Path:
        return self.data_dir / "fotos.csv"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "wabot.db"


def _tenants_dir() -> Path:
    env = os.environ.get(ENV_TENANTS_DIR)
    return Path(env) if env else DEFAULT_TENANTS_DIR


def _resolver_id(base: Path) -> str:
    elegido = os.environ.get(ENV_TENANT, "").strip()
    if elegido:
        return elegido
    existentes = sorted(p.name for p in base.iterdir() if (p / "tenant.toml").is_file()) if base.is_dir() else []
    if len(existentes) == 1:
        return existentes[0]
    raise TenantNoConfigurado(f"Definí {ENV_TENANT}: tenants disponibles en {base}: {', '.join(existentes) or 'ninguno'}")


def load_tenant(tenant_id: str | None = None, base: Path | None = None) -> Tenant:
    base = base or _tenants_dir()
    tid = tenant_id or _resolver_id(base)
    archivo = base / tid / "tenant.toml"
    if not archivo.is_file():
        raise TenantNoConfigurado(f"No existe {archivo}")
    datos = tomllib.loads(archivo.read_text(encoding="utf-8"))
    if datos.get("id") != tid:
        raise TenantNoConfigurado(f"{archivo}: id '{datos.get('id')}' no coincide con la carpeta '{tid}'")
    return Tenant(**datos, raiz=base / tid)
