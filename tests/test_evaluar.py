from pathlib import Path

from pipeline.evaluar import evaluar
from tests.conftest import FakeClasificador

RAIZ = Path(__file__).parent.parent


def test_clasificador_que_responde_siempre_consulta_segura():
    resultado = evaluar(FakeClasificador(), str(RAIZ / "evals/mensajes_esperados.csv"), str(RAIZ / "data"))

    assert resultado.total == 10
    assert resultado.categoria_ok == 3
    assert resultado.revision_ok == 4
    assert {f.mensaje_id for f in resultado.fallas} == {"M-01", "M-02", "M-04", "M-05", "M-06", "M-07", "M-09"}


def test_no_escribe_en_la_base_del_pipeline(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    evaluar(FakeClasificador(), str(RAIZ / "evals/mensajes_esperados.csv"), str(RAIZ / "data"))

    assert list(tmp_path.iterdir()) == []
