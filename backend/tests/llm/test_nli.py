from app.domain.loan import ATTRIBUTE_UNITS, LoanDomainPack
from app.engine.conflicts import detect_conflicts
from app.engine.graph import build_claim_graph
from app.llm.cache import CachedLLM, MemoryLLMCache
from app.llm.client import MockLLM
from app.llm.extract import NOTES_SOURCE_ID
from app.llm.nli import judge_employment
from app.models.claim import Attribute, Claim, SourceType
from app.models.policy import PolicyPack
from app.models.trace import Detector
from tests.conftest import AS_OF


def _text_claim(
    source_id: str, source_type: SourceType, text: str, application_id: str = "T-0001"
) -> Claim:
    return Claim.create(
        application_id=application_id,
        attribute=Attribute.EMPLOYMENT_TYPE,
        text_value=text,
        unit=ATTRIBUTE_UNITS[Attribute.EMPLOYMENT_TYPE],
        source_id=source_id,
        source_type=source_type,
        observed_at=AS_OF,
        raw_ref=f"{source_id}:employment",
    )


def test_nli_contradiction_creates_conflict(policy_pack: PolicyPack) -> None:
    notes = _text_claim(NOTES_SOURCE_ID, SourceType.SELF_DECLARED, "permanent")
    employer = _text_claim("employer_hr", SourceType.EMPLOYER_VERIFICATION, "contract")
    claims = (notes, employer)

    result = judge_employment(claims, CachedLLM(MockLLM(), MemoryLLMCache()))
    assert result.judgments == ((notes.id, employer.id, "CONTRADICT"),)

    domain = LoanDomainPack(policy_pack)
    graph = build_claim_graph(claims, domain, nli_judgments=result.judgments)
    conflicts = detect_conflicts(claims, graph, domain)

    assert len(conflicts) == 1
    assert conflicts[0].attribute is Attribute.EMPLOYMENT_TYPE
    assert conflicts[0].detector is Detector.NLI
    assert set(conflicts[0].claim_ids) == {notes.id, employer.id}
