from __future__ import annotations

import gzip
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator


@dataclass
class ParsedSubmission:
    scv_accession: str
    submitter_id: str
    submitter_name: str
    classification: str
    review_status: str
    date_last_evaluated: str | None
    condition: str | None
    origin: str | None


@dataclass
class ParsedVariant:
    variation_id: int
    vcv_accession: str
    gene_symbol: str
    hgvs: str | None
    chrom_grch38: str | None
    pos_grch38: int | None
    ref: str | None
    alt: str | None
    aggregate_classification: str
    aggregate_review_status: str
    submitter_count: int
    submissions: list[ParsedSubmission] = field(default_factory=list)


class BaseParser(ABC):
    """파일 형식별 파서의 공통 인터페이스."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _open(self):
        if self.path.suffix == ".gz":
            return gzip.open(self.path, "rb")
        return open(self.path, "rb")

    @abstractmethod
    def parse(self) -> Iterator[ParsedVariant]:
        """XML을 스트리밍 파싱하여 ParsedVariant를 순서대로 yield한다."""
        ...

    @classmethod
    @abstractmethod
    def can_handle(cls, path: Path) -> bool:
        """파일명·루트 태그를 보고 이 파서가 처리 가능한지 반환한다."""
        ...
