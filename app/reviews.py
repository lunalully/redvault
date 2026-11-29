"""Debrief técnico de cada laboratório.

Todo alvo já publica, no manifesto, o *walkthrough*, a *causa raiz* e a
*mitigação*. O debrief é a camada de aprendizagem que transforma esses três
textos numa sequência que ensina **por quê** e **como corrigir**:

    01 O que aconteceu      ← os primeiros passos do walkthrough (evidência)
    02 Por que a falha existe ← causa raiz, próxima da exploração
    03 Como identificar     ← a pergunta de investigação de cada hint
    04 Impacto              ← severidade derivada da dificuldade do alvo
    05 O que ensina         ← técnicas e ferramentas declaradas no alvo
    06 Como corrigir        ← mitigação + implementação segura + referências
    07 Referências          ← fontes do manifesto (primárias, não genéricas)

Nada aqui é inventado: cada bloco lê uma fonte do manifesto. Quando a fonte não
existe, o bloco é omitido em vez de preenchido com texto genérico.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from .models import Challenge, Hint, Reference, Solution

# Impacto por dificuldade: coerência com a curadoria do catálogo, não uma
# classificação CVSS inventada.
IMPACT_BY_DIFFICULTY = {
    "beginner": ("Baixo", "A falha afeta um usuário em um cenário de demonstração.", "aviso"),
    "easy": ("Moderado", "A falha expõe dado de outro usuário ou contorna uma checagem simples.", "aviso"),
    "medium": ("Alto", "A falha quebra uma fronteira de autorização entre contas ou papéis.", "alto"),
    "hard": ("Crítico", "A falha permite tomar a aplicação ou encadear acesso a dados privilegiados.", "critico"),
    "insane": ("Crítico", "A falha permite comprometer o alvo inteiro a partir de um único ponto de entrada.", "critico"),
}


@dataclass
class Debrief:
    happened: str = ""
    root_cause: str = ""
    identification: list[str] = field(default_factory=list)
    impact: tuple[str, str, str] = ("", "", "")
    learned: list[str] = field(default_factory=list)
    mitigation: str = ""
    references: list[Reference] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return bool(self.happened or self.root_cause or self.mitigation)


def first_paragraph(markdown: str) -> str:
    """Primeiro parágrafo não-vazio de um texto Markdown."""
    block: list[str] = []
    for line in (markdown or "").splitlines():
        stripped = line.strip()
        if not stripped:
            if block:
                break
            continue
        if stripped.startswith(("#", "|", "```")):
            if block:
                break
            continue
        block.append(stripped.lstrip(">-* ").strip())
    return " ".join(block)


def opening_excerpt(markdown: str, max_chars: int = 700) -> str:
    """Os primeiros passos do walkthrough, cortados num limite de parágrafo.

    O walkthrough completo continua disponível no painel de pós-ação; o debrief
    abre com a evidência que o operador já deveria ter encontrado.
    """
    text = (markdown or "").strip()
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    boundary = max(cut.rfind("\n\n"), cut.rfind("\n- "), cut.rfind("\n* "))
    if boundary > 200:
        return cut[:boundary].rstrip() + "\n\n*O caminho completo está no walkthrough, abaixo.*"
    return cut.rstrip() + "…\n\n*O caminho completo está no walkthrough, abaixo.*"


def build_debrief(
    challenge: Challenge,
    hints: list[Hint],
    solution: Solution | None,
    references: list[Reference],
) -> Debrief:
    debrief = Debrief()
    if solution is not None:
        debrief.happened = opening_excerpt(solution.walkthrough_md)
        debrief.root_cause = (solution.root_cause_md or "").strip()
        debrief.mitigation = (solution.mitigation_md or "").strip()
    # Como identificar: a pergunta de investigação de cada hint, nunca o texto
    # completo da dica (que continua com custo de XP no painel de hints).
    debrief.identification = [hint.title for hint in sorted(hints, key=lambda h: h.level)]
    debrief.impact = IMPACT_BY_DIFFICULTY.get(challenge.difficulty, IMPACT_BY_DIFFICULTY["medium"])
    debrief.learned = list(challenge.tech or []) + list(challenge.tags or [])
    debrief.references = list(references or [])
    return debrief


def debrief_open(progress) -> bool:
    """O debrief é liberado ao concluir o alvo ou abrir o walkthrough."""
    return bool(progress and (progress.status == "completed" or progress.solution_unlocked))


def latest_completion(challenges: list[Challenge], progress_rows) -> Challenge | None:
    """Alvo concluído mais recentemente (para o bloco de debrief no painel)."""
    completed = [row for row in progress_rows if row.status == "completed" and row.completed_at]
    if not completed:
        return None
    by_id = {challenge.id: challenge for challenge in challenges}
    completed.sort(key=lambda row: row.completed_at, reverse=True)
    for row in completed:
        challenge = by_id.get(row.challenge_id)
        if challenge is not None:
            return challenge
    return None


def days_since(value: datetime | None) -> int | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - value).days