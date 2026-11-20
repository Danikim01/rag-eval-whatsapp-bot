from modamayor.validar_datos import main

CAT = "modelo_id,modelo,color,talle,unidades,precio,categoria,subcategoria,descripcion,foto_url\n"
FOT = "foto_id,modelo_id,color,orden,archivo,url\n"
FILA_CAT = "blazer,Blazer,beige,T1,5,100,blazers,clasico,d,\n"
FILA_FOT = "blazer-beige-01,blazer,beige,1,blazer_beige_frontal.png,https://x.test/a.jpg\n"


def escribir(tmp_path, cat=CAT + FILA_CAT, fot=FOT + FILA_FOT):
    c = tmp_path / "cat.csv"
    f = tmp_path / "fot.csv"
    c.write_text(cat)
    f.write_text(fot)
    return ["--catalogo", str(c), "--fotos", str(f)]


def test_datos_ok_sale_0_y_resume_cobertura(tmp_path, capsys):
    assert main(escribir(tmp_path)) == 0
    assert "pares_con_foto" in capsys.readouterr().out


def test_datos_rotos_sale_1_y_lista_errores(tmp_path, capsys):
    args = escribir(tmp_path, fot=FOT)
    assert main(args) == 1
    assert "sin foto" in capsys.readouterr().out


def test_fila_de_catalogo_invalida_no_se_descarta_en_silencio(tmp_path, capsys):
    mala = "blazer,Blazer,beige,T1,muchas,100,blazers,clasico,d,\n"
    assert main(escribir(tmp_path, cat=CAT + FILA_CAT + mala)) == 1
    assert "fila 3" in capsys.readouterr().out


def test_hoja_de_fotos_invalida_sale_1(tmp_path, capsys):
    mala = "a,blazer,beige,1,a.png,http://x.test/a.jpg\n"
    assert main(escribir(tmp_path, fot=FOT + mala)) == 1
    assert "fila 2" in capsys.readouterr().out


def test_carpeta_verifica_archivos_en_ambos_sentidos(tmp_path, capsys):
    carpeta = tmp_path / "img"
    carpeta.mkdir()
    (carpeta / "otra.png").write_bytes(b"x")
    assert main(escribir(tmp_path) + ["--carpeta", str(carpeta)]) == 1
    salida = capsys.readouterr().out
    assert "blazer_beige_frontal.png" in salida
    assert "otra.png" in salida


def test_carpeta_consistente_sale_0(tmp_path):
    carpeta = tmp_path / "img"
    carpeta.mkdir()
    (carpeta / "blazer_beige_frontal.png").write_bytes(b"x")
    assert main(escribir(tmp_path) + ["--carpeta", str(carpeta)]) == 0


def test_red_exige_content_type_de_imagen(tmp_path, capsys):
    args = escribir(tmp_path) + ["--red"]
    assert main(args, head=lambda url: "image/jpeg") == 0
    assert main(args, head=lambda url: "text/html") == 1
    assert "https://x.test/a.jpg" in capsys.readouterr().out


def test_red_caida_es_error(tmp_path):
    def head(url):
        raise OSError("sin red")

    assert main(escribir(tmp_path) + ["--red"], head=head) == 1
