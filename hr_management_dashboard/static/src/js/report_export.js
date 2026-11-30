/** @odoo-module **/
import { registry } from "@web/core/registry";
import { download } from "@web/core/network/download";

/**
 * Print (pdf) / Excel (xlsx) of the HR Reports list and pivot screens.
 * The custom views are built from the standard "list" / "pivot" views at service start,
 * when every standard view is already registered (no dependency on internal file paths).
 */
function downloadHrReport(format, spec) {
    return download({
        url: `/hr_mgmt/export/${format}`,
        data: { data: JSON.stringify(spec) },
    });
}

registry.category("services").add("hr_report_export_views", {
    dependencies: [],
    start() {
        const views = registry.category("views");

        // ---- list reports: exports what the user sees (visible columns, filters, grouping, order)
        const listView = views.get("list");
        class HrReportListController extends listView.Controller {
            buildExportSpec() {
                const root = this.model.root;
                const exportable = new Set(this.getExportableFields().map((f) => f.name));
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
                    context: { lang: ctx.lang, tz: ctx.tz, allowed_company_ids: ctx.allowed_company_ids },
                };
            }
            onExportReport(format) {
                return downloadHrReport(format, this.buildExportSpec());
            }
        }
        views.add("hr_report_list", {
            ...listView,
            Controller: HrReportListController,
            buttonTemplate: "hr_management_dashboard.ListView.Buttons",
        });

        // ---- pivot reports: standard xlsx button + Print
        const pivotView = views.get("pivot");
        class HrReportPivotRenderer extends pivotView.Renderer {
            onPrintButtonClicked() {
                return downloadHrReport("pdf", { kind: "pivot", table: this.model.exportData() });
            }
        }
        views.add("hr_report_pivot", {
            ...pivotView,
            Renderer: HrReportPivotRenderer,
            buttonTemplate: "hr_management_dashboard.PivotView.Buttons",
        });
    },
});
