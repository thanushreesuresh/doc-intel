from dataclasses import dataclass
from pathlib import Path
import os


@dataclass(frozen=True)
class Settings:
    database_url: str
    files: Path
    upload_limit: int
    parser: str
    embedding: str
    generation: str

    @classmethod
    def load(cls):
        return cls(
            os.environ["DATABASE_URL"],
            Path(os.getenv("DOCINTEL_FILES", "data/originals")),
            int(os.getenv("UPLOAD_LIMIT_MB", "32")) * 1024 * 1024,
            os.getenv("PDF_PARSER", "docling"),
            os.getenv("EMBEDDING_PROVIDER", "bge"),
            os.getenv("GENERATION_PROVIDER", "test"),
        )

