from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterator

from .base import BaseParser, ParsedSubmission, ParsedVariant

# VCV aggregate classification 태그 우선순위 (신 포맷 ClassifiedRecord)
_AGG_CLS_TAGS = ("GermlineClassification", "SomaticClinicalImpact", "OncogenicityClassification")


class VCVReleaseParser(BaseParser):
    """ClinVarVCVRelease / ClinVarVariationRelease XML (2019+) 파서.

    루트 태그: <ClinVarVariationRelease>
    반복 단위: <VariationArchive>

    신 포맷 (2022+): RecordType="classified"  → <ClassifiedRecord>
    구 포맷 (2019-2021): RecordType="interpreted" → <InterpretedRecord>
    """

    @classmethod
    def can_handle(cls, path: Path) -> bool:
        name = path.name
        return "VCVRelease" in name or "VariationRelease" in name

    def parse(self) -> Iterator[ParsedVariant]:
        with self._open() as fh:
            for event, elem in ET.iterparse(fh, events=["end"]):
                if elem.tag != "VariationArchive":
                    continue
                # RecordType="included" 는 ClassifiedRecord/InterpretedRecord 없음 → 스킵
                if elem.get("RecordType") == "included":
                    elem.clear()
                    continue
                try:
                    variant = self._parse_variation_archive(elem)
                    if variant is not None:
                        yield variant
                finally:
                    elem.clear()

    # ------------------------------------------------------------------
    # VariationArchive 파싱
    # ------------------------------------------------------------------

    def _parse_variation_archive(self, elem) -> ParsedVariant | None:
        variation_id_str = elem.get("VariationID")
        if not variation_id_str:
            return None

        # 신 포맷 우선, 없으면 구 포맷
        record = elem.find("ClassifiedRecord")
        old_format = record is None
        if old_format:
            record = elem.find("InterpretedRecord")
        if record is None:
            return None

        vcv_accession = elem.get("Accession", "")

        gene_el = record.find("SimpleAllele/GeneList/Gene")
        gene_symbol = gene_el.get("Symbol", "") if gene_el is not None else ""

        hgvs = self._get_hgvs(record)
        loc = self._get_grch38_location(record)
        chrom_grch38 = loc.get("Chr") if loc is not None else None
        pos_str = loc.get("positionVCF") if loc is not None else None
        pos_grch38 = int(pos_str) if pos_str else None
        ref = loc.get("referenceAlleleVCF") if loc is not None else None
        alt = loc.get("alternateAlleleVCF") if loc is not None else None

        if old_format:
            agg_classification, agg_review_status = self._get_aggregate_classification_old(record)
        else:
            agg_classification, agg_review_status = self._get_aggregate_classification(record)

        try:
            submitter_count = int(elem.get("NumberOfSubmissions", "0"))
        except ValueError:
            submitter_count = 0

        submissions = self._parse_submissions(record, old_format=old_format)

        return ParsedVariant(
            variation_id=int(variation_id_str),
            vcv_accession=vcv_accession,
            gene_symbol=gene_symbol,
            hgvs=hgvs,
            chrom_grch38=chrom_grch38,
            pos_grch38=pos_grch38,
            ref=ref,
            alt=alt,
            aggregate_classification=agg_classification,
            aggregate_review_status=agg_review_status,
            submitter_count=submitter_count,
            submissions=submissions,
        )

    def _get_grch38_location(self, record):
        loc = record.find("SimpleAllele/Location/SequenceLocation[@Assembly='GRCh38'][@forDisplay='true']")
        if loc is None:
            loc = record.find("SimpleAllele/Location/SequenceLocation[@Assembly='GRCh38']")
        return loc

    def _get_hgvs(self, record) -> str | None:
        hgvs_els = record.findall("SimpleAllele/HGVSlist/HGVS[@Type='coding']")
        for hgvs_el in hgvs_els:
            nuc = hgvs_el.find("NucleotideExpression")
            if nuc is not None and nuc.get("MANESelect"):
                expr = nuc.findtext("Expression")
                if expr:
                    return expr.strip()
        for hgvs_el in hgvs_els:
            expr = hgvs_el.findtext("NucleotideExpression/Expression")
            if expr:
                return expr.strip()
        return None

    # ------------------------------------------------------------------
    # Aggregate classification — 신 포맷 (ClassifiedRecord)
    # ------------------------------------------------------------------

    def _get_aggregate_classification(self, record) -> tuple[str, str]:
        cls_container = record.find("Classifications")
        if cls_container is None:
            return ("", "")
        for tag in _AGG_CLS_TAGS:
            cls_el = cls_container.find(tag)
            if cls_el is not None:
                description = (cls_el.findtext("Description") or "").strip()
                review_status = (cls_el.findtext("ReviewStatus") or "").strip()
                return (description, review_status)
        return ("", "")

    # ------------------------------------------------------------------
    # Aggregate classification — 구 포맷 (InterpretedRecord)
    # <InterpretedRecord>
    #   <ReviewStatus>…</ReviewStatus>
    #   <Interpretations>
    #     <Interpretation Type="Clinical significance">
    #       <Description>Pathogenic</Description>
    # ------------------------------------------------------------------

    def _get_aggregate_classification_old(self, record) -> tuple[str, str]:
        review_status = (record.findtext("ReviewStatus") or "").strip()
        interp_el = record.find("Interpretations/Interpretation[@Type='Clinical significance']")
        if interp_el is None:
            # Type 속성 없는 경우 대비 첫 번째 Interpretation
            interp_el = record.find("Interpretations/Interpretation")
        description = (interp_el.findtext("Description") or "").strip() if interp_el is not None else ""
        return (description, review_status)

    # ------------------------------------------------------------------
    # ClinicalAssertion (SCV) 파싱
    # ------------------------------------------------------------------

    def _parse_submissions(self, record, *, old_format: bool = False) -> list[ParsedSubmission]:
        submissions = []
        for scv_el in record.findall("ClinicalAssertionList/ClinicalAssertion"):
            sub = self._parse_clinical_assertion(scv_el, old_format=old_format)
            if sub is not None:
                submissions.append(sub)
        return submissions

    def _parse_clinical_assertion(self, elem, *, old_format: bool = False) -> ParsedSubmission | None:
        accession_el = elem.find("ClinVarAccession")
        if accession_el is None:
            return None

        scv_accession = accession_el.get("Accession", "")
        submitter_id = accession_el.get("OrgID", "")
        submitter_name = accession_el.get("SubmitterName", "")

        if old_format:
            # <ReviewStatus>…</ReviewStatus>  (SCV 레벨)
            # <Interpretation DateLastEvaluated="…">
            #   <Description>Pathogenic</Description>
            # </Interpretation>
            cls_el = elem.find("Interpretation")
            if cls_el is None:
                return None
            date_last_evaluated = cls_el.get("DateLastEvaluated")
            classification = (cls_el.findtext("Description") or "").strip()
            review_status = (elem.findtext("ReviewStatus") or "").strip()
        else:
            # <Classification DateLastEvaluated="…">
            #   <ReviewStatus>…</ReviewStatus>
            #   <GermlineClassification>…</GermlineClassification>
            # </Classification>
            cls_el = elem.find("Classification")
            if cls_el is None:
                return None
            date_last_evaluated = cls_el.get("DateLastEvaluated")
            review_status = (cls_el.findtext("ReviewStatus") or "").strip()
            classification = ""
            for tag in _AGG_CLS_TAGS:
                text = cls_el.findtext(tag)
                if text:
                    classification = text.strip()
                    break

        condition_el = elem.find("TraitSet/Trait/Name/ElementValue[@Type='Preferred']")
        condition = condition_el.text.strip() if condition_el is not None and condition_el.text else None

        origin_el = elem.find("ObservedInList/ObservedIn/Sample/Origin")
        origin = origin_el.text.strip() if origin_el is not None and origin_el.text else None

        return ParsedSubmission(
            scv_accession=scv_accession,
            submitter_id=submitter_id,
            submitter_name=submitter_name,
            classification=classification,
            review_status=review_status,
            date_last_evaluated=date_last_evaluated,
            condition=condition,
            origin=origin,
        )
