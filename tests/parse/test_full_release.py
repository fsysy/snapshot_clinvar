from __future__ import annotations

import gzip
from pathlib import Path

import pytest

from snapshot_clinvar.parse.full_release import FullReleaseParser

# ---------------------------------------------------------------------------
# 단일 SCV, 구 포맷 (ClinicalSignificance)
# ---------------------------------------------------------------------------

_FULL_XML_SINGLE = """\
<?xml version="1.0" encoding="UTF-8"?>
<ReleaseSet Dated="2017-01-01" Type="full">
  <ClinVarSet ID="12345">
    <RecordStatus>current</RecordStatus>
    <Title>NM_017547.4(FOXRED1):c.1289A&gt;G AND Mitochondrial complex 1 deficiency</Title>
    <ReferenceClinVarAssertion ID="57513" DateLastUpdated="2010-10-01" DateCreated="2013-04-04">
      <ClinVarAccession Acc="RCV000012345" DateUpdated="2010-10-01" Type="RCV" Version="1"/>
      <RecordStatus>current</RecordStatus>
      <ClinicalSignificance DateLastEvaluated="2010-10-01">
        <ReviewStatus>no assertion criteria provided</ReviewStatus>
        <Description>Pathogenic</Description>
      </ClinicalSignificance>
      <MeasureSet Type="Variant" ID="6" Acc="VCV000000006" Version="1">
        <Measure Type="single nucleotide variant" ID="15045">
          <AttributeSet>
            <Attribute Type="HGVS, coding, RefSeq" Change="c.1289A&gt;G">NM_017547.4:c.1289A&gt;G</Attribute>
          </AttributeSet>
          <MeasureRelationship Type="variant in gene">
            <Symbol>
              <ElementValue Type="Preferred">FOXRED1</ElementValue>
            </Symbol>
          </MeasureRelationship>
          <SequenceLocation Assembly="GRCh38" Chr="11" positionVCF="126277517"
              referenceAlleleVCF="A" alternateAlleleVCF="G"/>
        </Measure>
      </MeasureSet>
      <TraitSet Type="Disease">
        <Trait Type="Disease">
          <Name>
            <ElementValue Type="Preferred">Mitochondrial complex 1 deficiency</ElementValue>
          </Name>
        </Trait>
      </TraitSet>
    </ReferenceClinVarAssertion>
    <ClinVarAssertion ID="20159">
      <ClinVarAccession Acc="SCV000020159" DateUpdated="2010-10-01" Type="SCV" Version="5"
          OrgID="3" SubmitterName="OMIM"/>
      <RecordStatus>current</RecordStatus>
      <ClinicalSignificance DateLastEvaluated="2010-10-01">
        <ReviewStatus>no assertion criteria provided</ReviewStatus>
        <Description>Pathogenic</Description>
      </ClinicalSignificance>
      <ObservedIn>
        <Sample>
          <Origin>germline</Origin>
        </Sample>
      </ObservedIn>
      <TraitSet Type="Disease">
        <Trait Type="Disease">
          <Name>
            <ElementValue Type="Preferred">Mitochondrial complex 1 deficiency</ElementValue>
          </Name>
        </Trait>
      </TraitSet>
    </ClinVarAssertion>
  </ClinVarSet>
</ReleaseSet>
"""

# ---------------------------------------------------------------------------
# Multi-SCV fixture (conflicting, MANE Select HGVS, GRCh37 혼재)
# ---------------------------------------------------------------------------

_FULL_XML_MULTI = """\
<?xml version="1.0" encoding="UTF-8"?>
<ReleaseSet Dated="2017-01-01" Type="full">
  <ClinVarSet ID="99999">
    <RecordStatus>current</RecordStatus>
    <ReferenceClinVarAssertion ID="1001">
      <ClinVarAccession Acc="RCV000099999" Type="RCV" Version="2"/>
      <RecordStatus>current</RecordStatus>
      <ClinicalSignificance DateLastEvaluated="2023-01-01">
        <ReviewStatus>criteria provided, conflicting classifications</ReviewStatus>
        <Description>Conflicting classifications of pathogenicity</Description>
      </ClinicalSignificance>
      <MeasureSet Type="Variant" ID="999" Acc="VCV000000999" Version="1">
        <Measure Type="single nucleotide variant" ID="99">
          <AttributeSet>
            <Attribute Type="HGVS, coding, RefSeq" MANESelect="true" Change="c.1A&gt;G">NM_007294.4:c.1A&gt;G</Attribute>
          </AttributeSet>
          <AttributeSet>
            <Attribute Type="HGVS, coding, RefSeq" Change="c.2A&gt;G">NM_000000.1:c.2A&gt;G</Attribute>
          </AttributeSet>
          <MeasureRelationship Type="variant in gene">
            <Symbol>
              <ElementValue Type="Preferred">BRCA1</ElementValue>
            </Symbol>
          </MeasureRelationship>
          <SequenceLocation Assembly="GRCh38" Chr="17" positionVCF="43094692"
              referenceAlleleVCF="G" alternateAlleleVCF="A"/>
          <SequenceLocation Assembly="GRCh37" Chr="17" positionVCF="41246481"
              referenceAlleleVCF="G" alternateAlleleVCF="A"/>
        </Measure>
      </MeasureSet>
    </ReferenceClinVarAssertion>
    <ClinVarAssertion ID="1">
      <ClinVarAccession Acc="SCV000001111" Type="SCV" Version="1"
          OrgID="11" SubmitterName="LabA"/>
      <ClinicalSignificance DateLastEvaluated="2023-01-01">
        <ReviewStatus>criteria provided, single submitter</ReviewStatus>
        <Description>Pathogenic</Description>
      </ClinicalSignificance>
      <ObservedIn><Sample><Origin>germline</Origin></Sample></ObservedIn>
      <TraitSet Type="Disease"><Trait Type="Disease">
        <Name><ElementValue Type="Preferred">Breast cancer</ElementValue></Name>
      </Trait></TraitSet>
    </ClinVarAssertion>
    <ClinVarAssertion ID="2">
      <ClinVarAccession Acc="SCV000002222" Type="SCV" Version="1"
          OrgID="22" SubmitterName="LabB"/>
      <ClinicalSignificance DateLastEvaluated="2022-06-01">
        <ReviewStatus>criteria provided, single submitter</ReviewStatus>
        <Description>Uncertain significance</Description>
      </ClinicalSignificance>
      <ObservedIn><Sample><Origin>germline</Origin></Sample></ObservedIn>
      <TraitSet Type="Disease"><Trait Type="Disease">
        <Name><ElementValue Type="Preferred">Breast cancer</ElementValue></Name>
      </Trait></TraitSet>
    </ClinVarAssertion>
  </ClinVarSet>
</ReleaseSet>
"""

# ---------------------------------------------------------------------------
# RecordStatus="removed" 는 yield하지 않아야 함
# ---------------------------------------------------------------------------

_FULL_XML_REMOVED = """\
<?xml version="1.0" encoding="UTF-8"?>
<ReleaseSet Dated="2017-01-01" Type="full">
  <ClinVarSet ID="77777">
    <RecordStatus>removed</RecordStatus>
    <ReferenceClinVarAssertion ID="9999">
      <ClinVarAccession Acc="RCV000077777" Type="RCV" Version="1"/>
      <MeasureSet Type="Variant" ID="777" Acc="VCV000000777" Version="1">
        <Measure Type="single nucleotide variant" ID="777"/>
      </MeasureSet>
    </ReferenceClinVarAssertion>
  </ClinVarSet>
</ReleaseSet>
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

def test_can_handle_full_release_name():
    assert FullReleaseParser.can_handle(Path("ClinVarFullRelease_2017-01.xml.gz"))


def test_cannot_handle_vcv_release():
    assert not FullReleaseParser.can_handle(Path("ClinVarVCVRelease_2024-01.xml.gz"))


def test_cannot_handle_variation_release():
    assert not FullReleaseParser.can_handle(Path("ClinVarVariationRelease_2024-01.xml.gz"))


# ---------------------------------------------------------------------------
# Single SCV
# ---------------------------------------------------------------------------

def test_parse_single_variant(tmp_path):
    path = _gz_path(tmp_path, _FULL_XML_SINGLE, "ClinVarFullRelease_2017-01.xml.gz")
    results = list(FullReleaseParser(path).parse())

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
    path = _gz_path(tmp_path, _FULL_XML_SINGLE, "ClinVarFullRelease_2017-01.xml.gz")
    v = list(FullReleaseParser(path).parse())[0]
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
# Multi-SCV / MANE Select HGVS / GRCh38 location selection
# ---------------------------------------------------------------------------

def test_parse_multi_submissions(tmp_path):
    path = _gz_path(tmp_path, _FULL_XML_MULTI, "ClinVarFullRelease_2017-01.xml.gz")
    results = list(FullReleaseParser(path).parse())

    assert len(results) == 1
    v = results[0]

    assert v.variation_id == 999
    assert v.submitter_count == 2
    assert len(v.submissions) == 2
    assert v.aggregate_classification == "Conflicting classifications of pathogenicity"

    scv_accs = {s.scv_accession for s in v.submissions}
    assert "SCV000001111" in scv_accs
    assert "SCV000002222" in scv_accs


def test_mane_select_hgvs_preferred(tmp_path):
    """MANESelect 속성 있는 HGVS를 우선 반환해야 한다."""
    path = _gz_path(tmp_path, _FULL_XML_MULTI, "ClinVarFullRelease_2017-01.xml.gz")
    v = list(FullReleaseParser(path).parse())[0]
    assert v.hgvs == "NM_007294.4:c.1A>G"


def test_grch38_location_only(tmp_path):
    """GRCh38 좌표만 추출, GRCh37은 무시해야 한다."""
    path = _gz_path(tmp_path, _FULL_XML_MULTI, "ClinVarFullRelease_2017-01.xml.gz")
    v = list(FullReleaseParser(path).parse())[0]
    assert v.chrom_grch38 == "17"
    assert v.pos_grch38 == 43094692


# ---------------------------------------------------------------------------
# RecordStatus="removed" 는 yield하지 않아야 함
# ---------------------------------------------------------------------------

def test_skip_removed_records(tmp_path):
    path = _gz_path(tmp_path, _FULL_XML_REMOVED, "ClinVarFullRelease_2017-01.xml.gz")
    results = list(FullReleaseParser(path).parse())
    assert results == []
