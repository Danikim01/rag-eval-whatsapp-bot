from business.agent.fotos_enviadas import FotosEnviadas

A = "https://x.test/a.jpg"
B = "https://x.test/b.jpg"
C = "https://x.test/c.jpg"


class Reloj:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_sin_registro_todo_esta_pendiente():
    enviadas = FotosEnviadas(clock=Reloj())
    assert enviadas.pendientes("c1", "Blazer", "Beige", [A, B]) == [A, B]


def test_filtra_las_ya_enviadas_y_conserva_el_orden():
    enviadas = FotosEnviadas(clock=Reloj())
    enviadas.registrar("c1", "Blazer", "Beige", [B])
    assert enviadas.pendientes("c1", "Blazer", "Beige", [A, B, C]) == [A, C]


def test_todo_enviado_devuelve_vacio():
    enviadas = FotosEnviadas(clock=Reloj())
    enviadas.registrar("c1", "Blazer", "Beige", [A, B])
    assert enviadas.pendientes("c1", "Blazer", "Beige", [A, B]) == []


def test_expira_a_los_10_minutos():
    reloj = Reloj()
    enviadas = FotosEnviadas(clock=reloj)
    enviadas.registrar("c1", "Blazer", "Beige", [A])
    reloj.now = 599
    assert enviadas.pendientes("c1", "Blazer", "Beige", [A]) == []
    reloj.now = 601
    assert enviadas.pendientes("c1", "Blazer", "Beige", [A]) == [A]


def test_las_conversaciones_son_independientes():
    enviadas = FotosEnviadas(clock=Reloj())
    enviadas.registrar("c1", "Blazer", "Beige", [A])
    assert enviadas.pendientes("c2", "Blazer", "Beige", [A]) == [A]


def test_modelo_y_color_se_normalizan():
    enviadas = FotosEnviadas(clock=Reloj())
    enviadas.registrar("c1", "Pollera CORTA", "Rojas", [A])
    assert enviadas.pendientes("c1", "pollera corta", "roja", [A]) == []


def test_colores_distintos_no_se_mezclan():
    enviadas = FotosEnviadas(clock=Reloj())
    enviadas.registrar("c1", "Blazer", "Beige", [A])
    assert enviadas.pendientes("c1", "Blazer", "Negro", [A]) == [A]


def test_color_ausente_es_una_clave_propia():
    enviadas = FotosEnviadas(clock=Reloj())
    enviadas.registrar("c1", "Blazer", None, [A])
    assert enviadas.pendientes("c1", "Blazer", None, [A]) == []
    assert enviadas.pendientes("c1", "Blazer", "Beige", [A]) == [A]


def test_purga_entradas_vencidas_al_consultar():
    reloj = Reloj()
    enviadas = FotosEnviadas(clock=reloj)
    enviadas.registrar("c1", "Blazer", "Beige", [A])
    reloj.now = 700
    enviadas.pendientes("c1", "Camisa", "Blanca", [B])
    assert enviadas.tamano() == 0


def test_registrar_renueva_el_vencimiento():
    reloj = Reloj()
    enviadas = FotosEnviadas(clock=reloj)
    enviadas.registrar("c1", "Blazer", "Beige", [A])
    reloj.now = 500
    enviadas.registrar("c1", "Blazer", "Beige", [A])
    reloj.now = 1000
    assert enviadas.pendientes("c1", "Blazer", "Beige", [A]) == []


def test_cupo_inicial_es_6():
    enviadas = FotosEnviadas(clock=Reloj())
    assert enviadas.cupo("c1") == 6


def test_cupo_descuenta_fotos_de_cualquier_prenda():
    enviadas = FotosEnviadas(clock=Reloj())
    enviadas.registrar("c1", "Blazer", "Beige", [A, B])
    enviadas.registrar("c1", "Camisa", None, [C])
    assert enviadas.cupo("c1") == 3


def test_cupo_es_por_conversacion():
    enviadas = FotosEnviadas(clock=Reloj())
    enviadas.registrar("c1", "Blazer", "Beige", [A, B, C])
    assert enviadas.cupo("c2") == 6


def test_cupo_se_libera_a_los_10_minutos():
    reloj = Reloj()
    enviadas = FotosEnviadas(clock=reloj)
    enviadas.registrar("c1", "Blazer", "Beige", [A, B, C, "d", "e", "f"])
    assert enviadas.cupo("c1") == 0
    reloj.now = 601
    assert enviadas.cupo("c1") == 6


def test_cupo_nunca_es_negativo():
    enviadas = FotosEnviadas(clock=Reloj())
    enviadas.registrar("c1", "Blazer", "Beige", [str(i) for i in range(9)])
    assert enviadas.cupo("c1") == 0


def test_desde_env_usa_fotos_max(monkeypatch):
    monkeypatch.setenv("FOTOS_MAX", "10")
    enviadas = FotosEnviadas.desde_env(clock=Reloj())
    enviadas.registrar("c1", "Blazer", "Beige", [A, B])
    assert enviadas.cupo("c1") == 8


def test_desde_env_sin_variable_usa_el_default(monkeypatch):
    monkeypatch.delenv("FOTOS_MAX", raising=False)
    assert FotosEnviadas.desde_env(clock=Reloj()).cupo("c1") == 6


def test_desde_env_invalida_usa_el_default(monkeypatch):
    monkeypatch.setenv("FOTOS_MAX", "abc")
    assert FotosEnviadas.desde_env(clock=Reloj()).cupo("c1") == 6


def test_limite_expone_el_maximo():
    assert FotosEnviadas(max_fotos=9).limite == 9


def test_purga_libera_nombres_y_envios_de_conversaciones_vencidas():
    reloj = Reloj()
    enviadas = FotosEnviadas(ttl=100, clock=reloj)
    for i in range(50):
        enviadas.registrar(f"c{i}", "Blazer", "Beige", [A])
    reloj.now = 101
    enviadas.tamano()
    assert enviadas._nombres == {}
    assert enviadas._envios == {}
    assert enviadas._enviadas == {}


def test_purga_conserva_lo_vigente():
    reloj = Reloj()
    enviadas = FotosEnviadas(ttl=100, clock=reloj)
    enviadas.registrar("viejo", "Blazer", "Beige", [A])
    reloj.now = 60
    enviadas.registrar("nuevo", "Chupin", "Negro", [B])
    reloj.now = 120
    enviadas.tamano()
    assert enviadas.modelos("nuevo") == ["Chupin"]
    assert enviadas.modelos("viejo") == []
    assert list(enviadas._envios) == ["nuevo"]
