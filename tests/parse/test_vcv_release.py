from __future__ import annotations

import gzip
import io
from pathlib import Path

import pytest

from snapshot_clinvar.parse.vcv_release import VCVReleaseParser

# ---------------------------------------------------------------------------
# Minimal in-memory XML fixture (단일 SCV, GermlineClassification)
# ---------------------------------------------------------------------------

_VCV_XML_SINGLE = """\
<?xml version="1.0" encoding="UTF-8"?>
<ClinVarVariationRelease ReleaseDate="2024-01-01">
  <VariationArchive RecordType="classified" VariationID="6" Accession="VCV000000006"
      NumberOfSubmissions="1" NumberOfSubmitters="1">
    <ClassifiedRecord>
      <SimpleAllele AlleleID="15045" VariationID="6">
        <GeneList>
          <Gene Symbol="FOXRED1" GeneID="55572" />
        </GeneList>
        <Location>
          <SequenceLocation Assembly="GRCh38" forDisplay="true" Chr="11"
              positionVCF="126277517" referenceAlleleVCF="A" alternateAlleleVCF="G" />
        </Location>
        <HGVSlist>
          <HGVS Type="coding">
            <NucleotideExpression sequenceAccessionVersion="NM_017547.4"
                change="c.1289A&gt;G" MANESelect="true">
              <Expression>NM_017547.4:c.1289A&gt;G</Expression>
            </NucleotideExpression>
          </HGVS>
        </HGVSlist>
      </SimpleAllele>
      <Classifications>
        <GermlineClassification DateLastEvaluated="2010-10-01"
            NumberOfSubmissions="1" NumberOfSubmitters="1">
          <ReviewStatus>no assertion criteria provided</ReviewStatus>
          <Description>Pathogenic</Description>
        </GermlineClassification>
      </Classifications>
      <ClinicalAssertionList>
        <ClinicalAssertion ID="20159">
          <ClinVarAccession Accession="SCV000020159" Type="SCV" Version="5"
              SubmitterName="OMIM" OrgID="3" />
          <Classification DateLastEvaluated="2010-10-01">
            <ReviewStatus>no assertion criteria provided</ReviewStatus>
            <GermlineClassification>Pathogenic</GermlineClassification>
          </Classification>
          <ObservedInList>
            <ObservedIn>
              <Sample>
                <Origin>germline</Origin>
              </Sample>
            </ObservedIn>
          </ObservedInList>
          <TraitSet Type="Disease">
            <Trait Type="Disease">
              <Name>
                <ElementValue Type="Preferred">Mitochondrial complex 1 deficiency</ElementValue>
              </Name>
            </Trait>
          </TraitSet>
        </ClinicalAssertion>
      </ClinicalAssertionList>
    </ClassifiedRecord>
  </VariationArchive>
</ClinVarVariationRelease>
"""

# ---------------------------------------------------------------------------
# Multi-SCV fixture (classifcation 충돌 케이스)
# ---------------------------------------------------------------------------

_VCV_XML_MULTI = """\
<?xml version="1.0" encoding="UTF-8"?>
<ClinVarVariationRelease ReleaseDate="2024-01-01">
  <VariationArchive RecordType="classified" VariationID="999" Accession="VCV000000999"
      NumberOfSubmissions="3" NumberOfSubmitters="3">
    <ClassifiedRecord>
      <SimpleAllele AlleleID="99">
        <GeneList>
          <Gene Symbol="BRCA1" GeneID="672" />
        </GeneList>
        <Location>
          <SequenceLocation Assembly="GRCh38" forDisplay="true" Chr="17"
              positionVCF="43094692" referenceAlleleVCF="G" alternateAlleleVCF="A" />
        </Location>
        <HGVSlist>
          <HGVS Type="coding">
            <NucleotideExpression sequenceAccessionVersion="NM_007294.4"
                change="c.1A&gt;G" MANESelect="true">
              <Expression>NM_007294.4:c.1A&gt;G</Expression>
            </NucleotideExpression>
          </HGVS>
        </HGVSlist>
      </SimpleAllele>
      <Classifications>
        <GermlineClassification>
          <ReviewStatus>criteria provided, conflicting classifications</ReviewStatus>
          <Description>Conflicting classifications of pathogenicity</Description>
        </GermlineClassification>
      </Classifications>
      <ClinicalAssertionList>
        <ClinicalAssertion ID="1">
          <ClinVarAccession Accession="SCV000001111" Type="SCV" SubmitterName="LabA" OrgID="11" />
          <Classification DateLastEvaluated="2023-01-01">
            <ReviewStatus>criteria provided, single submitter</ReviewStatus>
            <GermlineClassification>Pathogenic</GermlineClassification>
          </Classification>
          <ObservedInList><ObservedIn><Sample><Origin>germline</Origin></Sample></ObservedIn></ObservedInList>
          <TraitSet Type="Disease"><Trait Type="Disease">
            <Name><ElementValue Type="Preferred">Breast cancer</ElementValue></Name>
          </Trait></TraitSet>
        </ClinicalAssertion>
        <ClinicalAssertion ID="2">
          <ClinVarAccession Accession="SCV000002222" Type="SCV" SubmitterName="LabB" OrgID="22" />
          <Classification DateLastEvaluated="2022-06-01">
            <ReviewStatus>criteria provided, single submitter</ReviewStatus>
            <GermlineClassification>Uncertain significance</GermlineClassification>
          </Classification>
          <ObservedInList><ObservedIn><Sample><Origin>germline</Origin></Sample></ObservedIn></ObservedInList>
          <TraitSet Type="Disease"><Trait Type="Disease">
            <Name><ElementValue Type="Preferred">Breast cancer</ElementValue></Name>
          </Trait></TraitSet>
        </ClinicalAssertion>
      </ClinicalAssertionList>
    </ClassifiedRecord>
  </VariationArchive>
</ClinVarVariationRelease>
"""

_VCV_XML_INCLUDED = """\
<?xml version="1.0" encoding="UTF-8"?>
<ClinVarVariationRelease ReleaseDate="2024-01-01">
  <VariationArchive RecordType="included" VariationID="777" Accession="VCV000000777">
  </VariationArchive>
</ClinVarVariationRelease>
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _gz_path(tmp_path: Path, xml: str, name: str) -> Path:
    p = tmp_path / name
    with gzip.open(p, "wb") as f:
        f.write(xml.encode())
    return p


# ---------------------------------------------------------------------------
# can_handle
# ---------------------------------------------------------------------------

def test_can_handle_vcv_release_name():
    assert VCVReleaseParser.can_handle(Path("ClinVarVCVRelease_2024-01.xml.gz"))


def test_can_handle_variation_release_name():
    assert VCVReleaseParser.can_handle(Path("ClinVarVariationRelease_2024-01.xml.gz"))


def test_cannot_handle_full_release():
    assert not VCVReleaseParser.can_handle(Path("ClinVarFullRelease_2017-01.xml.gz"))


# ---------------------------------------------------------------------------
# Single SCV
# ---------------------------------------------------------------------------

def test_parse_single_variant(tmp_path):
    path = _gz_path(tmp_path, _VCV_XML_SINGLE, "ClinVarVCVRelease_2024-01.xml.gz")
    results = list(VCVReleaseParser(path).parse())

    assert len(results) == 1
    v = results[0]

    assert v.variation_id == 6
    assert v.vcv_accession == "VCV000000006"
    assert v.gene_symbol == "FOXRED1"
    assert v.hgvs == "NM_017547.4:c.1289A>G"
    assert v.chrom_grch38 == "11"
    assert v.pos_grch38 == 126277517
    assert v.ref == "A"
    assert v.alt == "G"
    assert v.aggregate_classification == "Pathogenic"
    assert v.aggregate_review_status == "no assertion criteria provided"
    assert v.submitter_count == 1
    assert len(v.submissions) == 1


def test_parse_single_submission_fields(tmp_path):
    path = _gz_path(tmp_path, _VCV_XML_SINGLE, "ClinVarVCVRelease_2024-01.xml.gz")
    v = list(VCVReleaseParser(path).parse())[0]
    s = v.submissions[0]

    assert s.scv_accession == "SCV000020159"
    assert s.submitter_id == "3"
    assert s.submitter_name == "OMIM"
    assert s.classification == "Pathogenic"
    assert s.review_status == "no assertion criteria provided"
    assert s.date_last_evaluated == "2010-10-01"
    assert s.condition == "Mitochondrial complex 1 deficiency"
    assert s.origin == "germline"


# ---------------------------------------------------------------------------
# Multi-SCV / conflicting
# ---------------------------------------------------------------------------

def test_parse_multi_submissions(tmp_path):
    path = _gz_path(tmp_path, _VCV_XML_MULTI, "ClinVarVariationRelease_2024-01.xml.gz")
    results = list(VCVReleaseParser(path).parse())

    assert len(results) == 1
    v = results[0]

    assert v.variation_id == 999
    assert v.submitter_count == 3
    assert len(v.submissions) == 2  # XML에 2개만 정의됨
    assert v.aggregate_classification == "Conflicting classifications of pathogenicity"

    scv_accs = {s.scv_accession for s in v.submissions}
    assert "SCV000001111" in scv_accs
    assert "SCV000002222" in scv_accs

    lab_a = next(s for s in v.submissions if s.scv_accession == "SCV000001111")
    assert lab_a.classification == "Pathogenic"

    lab_b = next(s for s in v.submissions if s.scv_accession == "SCV000002222")
    assert lab_b.classification == "Uncertain significance"


# ---------------------------------------------------------------------------
# RecordType="included" 는 yield하지 않아야 함
# ---------------------------------------------------------------------------

def test_skip_included_records(tmp_path):
    path = _gz_path(tmp_path, _VCV_XML_INCLUDED, "ClinVarVCVRelease_2024-01.xml.gz")
    results = list(VCVReleaseParser(path).parse())
    assert results == []
