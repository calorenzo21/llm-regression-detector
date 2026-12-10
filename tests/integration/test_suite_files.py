import pytest
from pydantic import ValidationError

from regression_detector.repositories.suite_files import file_hash, load_dataset, load_prompt

PROMPT_YAML = """\
version: 1
timestamp: "2026-07-08T10:00:00Z"
system_prompt: |
  Clasifica emails.
few_shots:
  - email: "hola"
    category: billing
    summary: "saludo"
"""

CASE = (
    '{"id": "b-001", "email": "me cobraron doble", "expected_category": "billing", '
    '"expected_summary": "cobro doble", "expected_difficulty": "easy", "notes": "n"}'
)


def test_load_prompt_incluye_hash(tmp_path):
    ruta = tmp_path / "p.yaml"
    ruta.write_text(PROMPT_YAML)
    prompt = load_prompt(str(ruta))
    assert prompt.version == 1
    assert prompt.hash == file_hash(str(ruta))


def test_hash_cambia_si_cambia_el_contenido(tmp_path):
    ruta = tmp_path / "p.yaml"
    ruta.write_text(PROMPT_YAML)
    antes = file_hash(str(ruta))
    ruta.write_text(PROMPT_YAML.replace("Clasifica", "Ordena"))
    assert file_hash(str(ruta)) != antes


def test_load_dataset_salta_lineas_vacias(tmp_path):
    ruta = tmp_path / "d.jsonl"
    ruta.write_text(f"{CASE}\n\n{CASE.replace('b-001', 'b-002')}\n")
    dataset = load_dataset(str(ruta))
    assert [c.id for c in dataset.cases] == ["b-001", "b-002"]
    assert dataset.hash == file_hash(str(ruta))


def test_load_dataset_falla_ruidoso_con_categoria_invalida(tmp_path):
    ruta = tmp_path / "d.jsonl"
    ruta.write_text(CASE.replace("billing", "facturas") + "\n")
    with pytest.raises(ValidationError):
        load_dataset(str(ruta))
