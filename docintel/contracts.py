"""Wire types shared by the API, worker and model adapters."""
from typing import Literal, Protocol
from pydantic import BaseModel, Field, StringConstraints, model_validator
from typing_extensions import Annotated

Identifier = Annotated[str, StringConstraints(min_length=1)]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Ask(BaseModel):
    kind: Literal["question"] = "question"
    version_ids: list[Identifier] = Field(min_length=1, max_length=50)
    question: Question


class Evidence(BaseModel):
    id: str
    version_id: str
    filename: str
    page: int = Field(ge=1)
    section: str
    text: str
    region: tuple[float, float, float, float] | None = None


class ProposedClaim(BaseModel):
    text: Question
    evidence_ids: list[Identifier] = Field(min_length=1)


class Draft(BaseModel):
    claims: list[ProposedClaim] = Field(default_factory=list, max_length=20)
    gaps: list[str] = Field(default_factory=list, max_length=20)


class Claim(BaseModel):
    text: str
    citations: list[Evidence] = Field(min_length=1)


class Answer(BaseModel):
    status: Literal["answered", "partial", "insufficient_evidence"]
    claims: list[Claim]
    gaps: list[str]

    @model_validator(mode="after")
    def match_status(self):
        expected = ("partial" if self.gaps else "answered") if self.claims else "insufficient_evidence"
        if self.status != expected or (not self.claims and not self.gaps):
            raise ValueError("answer status must match its claims and gaps")
        return self


class GenerationProvider(Protocol):
    def propose(self, question: str, evidence: list[Evidence]) -> Draft: ...
    def supports(self, question: str, claim: str, evidence: list[Evidence]) -> bool: ...


class EmbeddingProvider(Protocol):
    revision: str
    def chunks(self, text: str, *, context: str = "") -> list[str]: ...
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class JobReceipt(BaseModel):
    job_id: Identifier


class UploadReceipt(JobReceipt):
    id: Identifier
    version_id: Identifier
    status: Literal["queued", "running", "ready", "failed"]


class LibraryDocument(UploadReceipt):
    filename: str
    pages: int = Field(ge=1)
    warnings: list[str]
    error: str | None


class JobStatus(BaseModel):
    id: Identifier
    kind: Literal["ingest", "reindex", "question"]
    status: Literal["queued", "running", "done", "failed"]
    attempts: int = Field(ge=0)
    error: str | None
    result_id: str | None


class Coverage(BaseModel):
    filename: str
    warnings: list[str]


class QuestionResult(Answer):
    question: Question
    version_ids: list[Identifier]
    coverage: list[Coverage]
    provider: str
