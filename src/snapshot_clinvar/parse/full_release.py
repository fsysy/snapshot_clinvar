from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterator

from .base import BaseParser, ParsedSubmission, ParsedVariant

# VCV aggregate classification 태그 우선순위 (구 포맷 호환)
_AGG_CLS_TAGS = ("GermlineClassification", "SomaticClinicalImpact", "OncogenicityClassification")


class FullReleaseParser(BaseParser):
    """ClinVarFullRelease XML (2015-2018) 파서.

    루트 태그: <ReleaseSet>
    반복 단위: <ClinVarSet>
    """

    @classmethod
    def can_handle(cls, path: Path) -> bool:
        return "FullRelease" in path.name

    def parse(self) -> Iterator[ParsedVariant]:
        with self._open() as fh:
            for event, elem in ET.iterparse(fh, events=["end"]):
                if elem.tag != "ClinVarSet":
                    continue
                record_status = (elem.findtext("RecordStatus") or "").strip().lower()
                if record_status != "current":
                    elem.clear()
                    continue
                try:
                    variant = self._parse_clinvarset(elem)
                    if variant is not None:
                        yield variant
                finally:
                    elem.clear()

    # ------------------------------------------------------------------
    # ClinVarSet 파싱
    # ------------------------------------------------------------------

    def _parse_clinvarset(self, elem) -> ParsedVariant | None:
        ref = elem.find("ReferenceClinVarAssertion")
        if ref is None:
            return None

        measure_set = ref.find("MeasureSet")
        if measure_set is None:
            return None

        variation_id_str = measure_set.get("ID")
        if not variation_id_str:
            return None

        vcv_accession = measure_set.get("Acc", "")

        measure = measure_set.find("Measure")

        gene_symbol = ""
        if measure is not None:
            gene_el = measure.find("MeasureRelationship/Symbol/ElementValue[@Type='Preferred']")
            gene_symbol = gene_el.text.strip() if gene_el is not None and gene_el.text else ""

        hgvs = self._get_hgvs(measure)
        loc = self._get_grch38_location(measure)
        chrom_grch38 = loc.get("Chr") if loc is not None else None
        pos_str = loc.get("positionVCF") if loc is not None else None
        pos_grch38 = int(pos_str) if pos_str else None
        ref_allele = loc.get("referenceAlleleVCF") if loc is not None else None
        alt_allele = loc.get("alternateAlleleVCF") if loc is not None else None

        agg_classification, agg_review_status = self._get_aggregate_classification(ref)

        scv_elements = elem.findall("ClinVarAssertion")
        submitter_count = len(scv_elements)
        submissions = []
        for el in scv_elements:
            s = self._parse_clinvar_assertion(el)
            if s is not None:
                submissions.append(s)

        return ParsedVariant(
            variation_id=int(variation_id_str),
            vcv_accession=vcv_accession,
            gene_symbol=gene_symbol,
            hgvs=hgvs,
            chrom_grch38=chrom_grch38,
            pos_grch38=pos_grch38,
            ref=ref_allele,
            alt=alt_allele,
            aggregate_classification=agg_classification,
            aggregate_review_status=agg_review_status,
            submitter_count=submitter_count,
            submissions=submissions,
        )

    def _get_grch38_location(self, measure):
        if measure is None:
            return None
        return measure.find("SequenceLocation[@Assembly='GRCh38']")

    def _get_hgvs(self, measure) -> str | None:
        if measure is None:
            return None
        # MANE Select 우선
        for attr in measure.findall("AttributeSet/Attribute[@Type='HGVS, coding, RefSeq']"):
            if attr.get("MANESelect") and attr.text:
                return attr.text.strip()
        # 첫 번째 coding RefSeq fallback
        attr = measure.find("AttributeSet/Attribute[@Type='HGVS, coding, RefSeq']")
        if attr is not None and attr.text:
            return attr.text.strip()
        return None

    def _get_aggregate_classification(self, ref) -> tuple[str, str]:
        # 신 포맷: Classifications 컨테이너
        cls_container = ref.find("Classifications")
        if cls_container is not None:
            for tag in _AGG_CLS_TAGS:
                cls_el = cls_container.find(tag)
                if cls_el is not None:
                    description = (cls_el.findtext("Description") or "").strip()
                    review_status = (cls_el.findtext("ReviewStatus") or "").strip()
                    return (description, review_status)
        # 구 포맷: ClinicalSignificance
        clin_sig = ref.find("ClinicalSignificance")
        if clin_sig is not None:
            description = (clin_sig.findtext("Description") or "").strip()
            review_status = (clin_sig.findtext("ReviewStatus") or "").strip()
            return (description, review_status)
        return ("", "")

    # ------------------------------------------------------------------
    # ClinVarAssertion (SCV) 파싱
    # ------------------------------------------------------------------

    def _parse_clinvar_assertion(self, elem) -> ParsedSubmission | None:
        accession_el = elem.find("ClinVarAccession")
        if accession_el is None:
            return None

        # FullRelease는 "Acc" 속성, VCVRelease는 "Accession" 속성
        scv_accession = accession_el.get("Acc") or accession_el.get("Accession", "")
        submitter_id = accession_el.get("OrgID", "")
        submitter_name = accession_el.get("SubmitterName", "")

        date_last_evaluated = None
        review_status = ""
        classification = ""

        # 신 포맷: Classification 엘리먼트
        cls_el = elem.find("Classification")
        if cls_el is not None:
            date_last_evaluated = cls_el.get("DateLastEvaluated")
            review_status = (cls_el.findtext("ReviewStatus") or "").strip()
            for tag in _AGG_CLS_TAGS:
                text = cls_el.findtext(tag)
                if text:
                    classification = text.strip()
                    break
            if not classification:
                classification = (cls_el.findtext("Description") or "").strip()
        else:
            # 구 포맷: ClinicalSignificance 엘리먼트
            clin_sig = elem.find("ClinicalSignificance")
            if clin_sig is not None:
                date_last_evaluated = clin_sig.get("DateLastEvaluated")
                review_status = (clin_sig.findtext("ReviewStatus") or "").strip()
                classification = (clin_sig.findtext("Description") or "").strip()

        condition_el = elem.find("TraitSet/Trait/Name/ElementValue[@Type='Preferred']")
        condition = condition_el.text.strip() if condition_el is not None and condition_el.text else None

        origin_el = elem.find("ObservedIn/Sample/Origin")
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
