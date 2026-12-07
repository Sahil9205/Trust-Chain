import * as XLSX from "xlsx";

import { downloadBlob } from "@/lib/export/download";
import type { DecisionReport } from "@/lib/export/report";
import { reportFileStamp } from "@/lib/export/report";

function sheetFromObjects(rows: Record<string, string>[]): XLSX.WorkSheet {
  if (!rows.length) return XLSX.utils.aoa_to_sheet([["(none)"]]);
  return XLSX.utils.json_to_sheet(rows);
}

function appendReportSheets(workbook: XLSX.WorkBook, report: DecisionReport, prefix: string): void {
  const label = prefix ? `${prefix} ` : "";
  XLSX.utils.book_append_sheet(
    workbook,
    XLSX.utils.json_to_sheet(report.summary),
    truncateSheetName(`${label}Summary`),
  );
  XLSX.utils.book_append_sheet(
    workbook,
    sheetFromObjects(report.evidence),
    truncateSheetName(`${label}Evidence`),
  );
  XLSX.utils.book_append_sheet(
    workbook,
    sheetFromObjects(report.conflicts),
    truncateSheetName(`${label}Conflicts`),
  );
  XLSX.utils.book_append_sheet(
    workbook,
    sheetFromObjects(report.resolution),
    truncateSheetName(`${label}Resolution`),
  );
  XLSX.utils.book_append_sheet(
    workbook,
    sheetFromObjects(report.policy),
    truncateSheetName(`${label}Policy`),
  );
  XLSX.utils.book_append_sheet(
    workbook,
    sheetFromObjects(report.reasons),
    truncateSheetName(`${label}Reasons`),
  );
  if (report.missing.length) {
    XLSX.utils.book_append_sheet(
      workbook,
      sheetFromObjects(report.missing),
      truncateSheetName(`${label}Missing`),
    );
  }
}

/** Excel sheet names max 31 chars and cannot contain : \\ / ? * [ ] */
function truncateSheetName(name: string): string {
  const cleaned = name.replace(/[:\\/?*[\]]/g, "-");
  return cleaned.length <= 31 ? cleaned : cleaned.slice(0, 31);
}

function indexRows(reports: DecisionReport[]): Record<string, string>[] {
  return reports.map((report) => {
    const byField = Object.fromEntries(report.summary.map((row) => [row.field, row.value]));
    return {
      application_id: report.application_id,
      trace_id: report.trace_id,
      label: byField.label ?? "",
      p_cal: byField.p_cal ?? "",
      evidence_confidence: byField.evidence_confidence ?? "",
      params_version: byField.params_version ?? "",
      conflict_count: String(report.conflicts.length),
      missing_count: String(report.missing.length),
      policy_fails: String(report.policy.filter((p) => p.status === "fail").length),
    };
  });
}

/** Download one or more full decision reports as .xlsx */
export function exportReportsToExcel(reports: DecisionReport[]): void {
  if (!reports.length) return;

  const workbook = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(workbook, sheetFromObjects(indexRows(reports)), "Index");

  if (reports.length === 1) {
    appendReportSheets(workbook, reports[0], "");
  } else {
    reports.forEach((report, i) => {
      const prefix = `${i + 1}-${report.application_id}`.slice(0, 12);
      appendReportSheets(workbook, report, prefix);
    });
  }

  const stamp = reportFileStamp();
  const name =
    reports.length === 1
      ? `trustchain-${reports[0].application_id}-${stamp}.xlsx`
      : `trustchain-decisions-${reports.length}-${stamp}.xlsx`;

  const buffer = XLSX.write(workbook, { bookType: "xlsx", type: "array" }) as ArrayBuffer;
  downloadBlob(
    new Blob([buffer], {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }),
    name,
  );
}
