from pathlib import Path

import pytest

from business.tenant import Tenant, TenantNoConfigurado, load_tenant

TOML = 'id = "{id}"\nnombre = "N"\nrubro = "r"\nweb_url = "https://x"\ncontacto_phone = "5491100000000"\nidentidad = "soy {id}"\n'


def _crear(base: Path, tid: str, id_toml: str | None = None) -> None:
    (base / tid).mkdir(parents=True)
    (base / tid / "tenant.toml").write_text(TOML.format(id=id_toml or tid))


def test_carga_por_id(tmp_path: Path) -> None:
    _crear(tmp_path, "a")
    t = load_tenant("a", base=tmp_path)
    assert isinstance(t, Tenant)
    assert t.identidad == "soy a"
    assert t.catalogo_csv == tmp_path / "a" / "data" / "catalogo.csv"
    assert t.db_path == tmp_path / "a" / "data" / "wabot.db"


def test_unico_tenant_se_elige_solo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TENANT", raising=False)
    _crear(tmp_path, "solo")
    assert load_tenant(base=tmp_path).id == "solo"


def test_varios_sin_variable_falla(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TENANT", raising=False)
    _crear(tmp_path, "a")
    _crear(tmp_path, "b")
    with pytest.raises(TenantNoConfigurado):
        load_tenant(base=tmp_path)


def test_variable_elige_tenant(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _crear(tmp_path, "a")
    _crear(tmp_path, "b")
    monkeypatch.setenv("TENANT", "b")
    assert load_tenant(base=tmp_path).id == "b"


def test_id_no_coincide_con_carpeta(tmp_path: Path) -> None:
    _crear(tmp_path, "a", id_toml="otro")
    with pytest.raises(TenantNoConfigurado):
        load_tenant("a", base=tmp_path)


def test_tenant_inexistente(tmp_path: Path) -> None:
    with pytest.raises(TenantNoConfigurado):
        load_tenant("nope", base=tmp_path)


def test_tenant_sistar_real_carga() -> None:
    t = load_tenant("sistar")
    assert "Sistar" in t.identidad
