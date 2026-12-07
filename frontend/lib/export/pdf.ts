import { jsPDF } from "jspdf";
import autoTable from "jspdf-autotable";

import type { DecisionReport, EvidenceRow } from "@/lib/export/report";
import { reportFileStamp } from "@/lib/export/report";

type DocWithAutoTable = jsPDF & { lastAutoTable?: { finalY: number } };

function evidenceBody(rows: EvidenceRow[]): string[][] {
  return rows.map((row) => [row.attribute, row.value, row.unit, row.source_id, row.source_type]);
}

function addSection(
  doc: DocWithAutoTable,
  title: string,
  head: string[],
  body: string[][],
  startY: number,
): number {
  const pageWidth = doc.internal.pageSize.getWidth();
  const margin = 14;
  let y = startY;

  if (y > doc.internal.pageSize.getHeight() - 40) {
    doc.addPage();
    y = 16;
  }

  doc.setFont("helvetica", "bold");
  doc.setFontSize(11);
  doc.setTextColor(0, 0, 0);
  doc.text(title, margin, y);
  y += 4;

  if (!body.length) {
    doc.setFont("helvetica", "normal");
    doc.setFontSize(9);
    doc.setTextColor(100, 100, 100);
    doc.text("None", margin, y + 6);
    return y + 14;
  }

  autoTable(doc, {
    startY: y,
    head: [head],
    body,
    margin: { left: margin, right: margin },
    styles: {
      fontSize: 8,
      cellPadding: 2,
      textColor: [0, 0, 0],
      lineColor: [220, 200, 200],
      lineWidth: 0.2,
    },
    headStyles: {
      fillColor: [131, 0, 0],
      textColor: [255, 255, 255],
      fontStyle: "bold",
    },
    alternateRowStyles: { fillColor: [250, 246, 246] },
    tableWidth: pageWidth - margin * 2,
  });

  return (doc.lastAutoTable?.finalY ?? y) + 10;
}

function writeReport(doc: DocWithAutoTable, report: DecisionReport, first: boolean): void {
  if (!first) doc.addPage();

  const margin = 14;
  doc.setFont("helvetica", "bold");
  doc.setFontSize(16);
  doc.setTextColor(0, 0, 0);
  doc.text("TrustChain decision report", margin, 18);

  doc.setFont("helvetica", "normal");
  doc.setFontSize(10);
  doc.setTextColor(80, 80, 80);
  doc.text(`${report.application_id}  ·  ${report.trace_id}`, margin, 26);
  doc.text("Synthetic data only. Not a production underwriting system.", margin, 32);

  let y = 40;
  y = addSection(
    doc,
    "Why this decision (approve / refer / reject)",
    ["Field", "Value"],
    report.decision_why.map((row) => [row.field, row.value]),
    y,
  );
  y = addSection(
    doc,
    "Applicant claims (what they declared)",
    ["Attribute", "Value", "Unit", "Source", "Type"],
    evidenceBody(report.applicant_claims),
    y,
  );
  y = addSection(
    doc,
    "Verified / third-party evidence (actual sources)",
    ["Attribute", "Value", "Unit", "Source", "Type"],
    evidenceBody(report.verified_evidence),
    y,
  );
  y = addSection(
    doc,
    "What the engine settled on (resolution)",
    ["Attribute", "Value", "Source", "Reliability", "Method"],
    report.resolution.map((row) => [
      row.attribute,
      row.value,
      row.source_type,
      row.effective_reliability,
      row.method,
    ]),
    y,
  );
  y = addSection(
    doc,
    "Conflicts",
    ["Attribute", "Claims", "Difference", "Resolved to", "Ambiguous"],
    report.conflicts.map((row) => [
      row.attribute,
      row.claim_ids,
      row.difference,
      row.resolved_to,
      row.ambiguous,
    ]),
    y,
  );
  y = addSection(
    doc,
    "Policy checks",
    ["Rule", "Status", "Hard", "Value", "Threshold"],
    report.policy.map((row) => [row.rule_id, row.status, row.hard, row.value, `${row.op} ${row.threshold}`]),
    y,
  );
  y = addSection(
    doc,
    "Reasons",
    ["Code", "Text"],
    report.reasons.map((row) => [row.code, row.text]),
    y,
  );
  addSection(
    doc,
    "Technical summary",
    ["Field", "Value"],
    report.summary.map((row) => [row.field, row.value]),
    y,
  );
}

/** Download one or more full decision reports as .pdf */
export function exportReportsToPdf(reports: DecisionReport[]): void {
  if (!reports.length) return;

  const doc = new jsPDF({ unit: "mm", format: "a4" }) as DocWithAutoTable;
  reports.forEach((report, index) => writeReport(doc, report, index === 0));

  const stamp = reportFileStamp();
  const name =
    reports.length === 1
      ? `trustchain-${reports[0].application_id}-${stamp}.pdf`
      : `trustchain-decisions-${reports.length}-${stamp}.pdf`;

  doc.save(name);
}
