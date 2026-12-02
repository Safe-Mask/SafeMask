"""Publicação do frontend aguarda o CI do mesmo commit e não usa PRs externos."""
import os
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
WORKFLOW = RAIZ / ".github/workflows/vercel-merge.yml"


def test_deploy_so_apos_ci_da_main_aprovado():
    texto = WORKFLOW.read_text()
    assert "workflow_run:" in texto
    assert 'workflows: ["CI backend"]' in texto
    assert "types: [completed]" in texto
    assert "github.event.workflow_run.conclusion == 'success'" in texto
    assert "github.event.workflow_run.event == 'push'" in texto
    assert "github.event.workflow_run.head_branch == 'main'" in texto
    assert "github.event.workflow_run.head_repository.full_name == github.repository" in texto
    assert "ref: ${{ github.event.workflow_run.head_sha }}" in texto
    assert "steps.verificar_sha.outputs.deploy == 'true'" in texto
    assert "scripts/validar_sha_deploy.sh" in texto


def _verificar(tmp_path, atual, candidato, retorno=0):
    git = tmp_path / "git"
    git.write_text(
        "#!/bin/sh\n"
        "test \"$1 $2 $3 $4\" = 'ls-remote --exit-code origin refs/heads/main' || exit 99\n"
        "printf '%s\\trefs/heads/main\\n' \"$SHA_ATUAL\"\n"
        "exit \"$RETORNO_GIT\"\n"
    )
    git.chmod(0o700)
    saida = tmp_path / "saida"
    env = dict(os.environ, PATH=str(tmp_path) + os.pathsep + os.environ["PATH"],
               SHA_ATUAL=atual, RETORNO_GIT=str(retorno), SHA_CANDIDATO=candidato,
               GITHUB_OUTPUT=str(saida))
    resultado = subprocess.run(["bash", str(RAIZ / "scripts/validar_sha_deploy.sh")],
                               env=env, capture_output=True, text=True)
    return resultado, saida.read_text() if saida.exists() else ""


def test_sha_atual_pode_publicar(tmp_path):
    processo, saida = _verificar(tmp_path, "a" * 40, "a" * 40)
    assert processo.returncode == 0
    assert saida == "deploy=true\n"


def test_ci_antigo_nao_pode_publicar(tmp_path):
    processo, saida = _verificar(tmp_path, "b" * 40, "a" * 40)
    assert processo.returncode == 0
    assert saida == "deploy=false\n"


def test_falha_consulta_remota_nao_libera_deploy(tmp_path):
    processo, saida = _verificar(tmp_path, "a" * 40, "a" * 40, retorno=1)
    assert processo.returncode != 0
    assert "deploy=true" not in saida
