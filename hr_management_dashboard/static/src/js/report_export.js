/** @odoo-module **/
import { registry } from "@web/core/registry";
import { download } from "@web/core/network/download";
import { listView } from "@web/views/list/list_view";
import { ListController } from "@web/views/list/list_controller";
import { pivotView } from "@web/views/pivot/pivot_view";
import { PivotRenderer } from "@web/views/pivot/pivot_renderer";

/**
 * Download the Print (pdf) or Excel (xlsx) version of a report.
 * `spec` describes the report, the server builds the file (/hr_mgmt/export/<format>).
 */
export function downloadHrReport(format, spec) {
    return download({
        url: `/hr_mgmt/export/${format}`,
        data: { data: JSON.stringify(spec) },
    });
}

/**
 * List reports: exports exactly what the user sees - the visible columns, the active
 * filters / search, the grouping and the sort order (or only the selected lines).
 */
export class HrReportListController extends ListController {
    buildExportSpec() {
        const root = this.model.root;
        const exportable = new Set(this.getExportableFields().map((field) => field.name));
        const seen = new Set();
        const fields = [];
        for (const col of this.archInfo.columns) {
            if (col.type !== "field" || !exportable.has(col.name) || seen.has(col.name)) {
                continue;
            }
            seen.add(col.name);
            fields.push({
                name: col.name,
                label: col.label || root.fields[col.name]?.string || col.name,
            });
        }
        const ctx = root.context || {};
        const config = this.env.config || {};
        const hasSelection = !root.isDomainSelected && root.selection.length > 0;
        return {
            kind: "list",
            model: root.resModel,
            title: (config.getDisplayName && config.getDisplayName()) || "",
            domain: root.domain,
            groupby: root.groupBy,
            order: (root.orderBy || []).map((o) => ({ name: o.name, asc: o.asc !== false })),
            ids: hasSelection ? root.selection.map((rec) => rec.resId) : false,
            fields,
            context: {
                lang: ctx.lang,
                tz: ctx.tz,
                allowed_company_ids: ctx.allowed_company_ids,
            },
        };
    }

    onExportReport(format) {
        return downloadHrReport(format, this.buildExportSpec());
    }
}

registry.category("views").add("hr_report_list", {
    ...listView,
    Controller: HrReportListController,
    buttonTemplate: "hr_management_dashboard.ListView.Buttons",
});

/**
 * Pivot reports already have the standard "Download xlsx" button; add "Print" (pdf).
 */
export class HrReportPivotRenderer extends PivotRenderer {
    onPrintButtonClicked() {
        return downloadHrReport("pdf", { kind: "pivot", table: this.model.exportData() });
    }
}

registry.category("views").add("hr_report_pivot", {
    ...pivotView,
    Renderer: HrReportPivotRenderer,
    buttonTemplate: "hr_management_dashboard.PivotView.Buttons",
});
