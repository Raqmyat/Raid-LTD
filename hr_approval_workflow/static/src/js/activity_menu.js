/** @odoo-module **/
import { patch } from "@web/core/utils/patch";
import { ActivityMenu } from "@mail/core/web/activity_menu";

// A single pay run waiting for the user: open it directly instead of the list
patch(ActivityMenu.prototype, {
    openActivityGroup(group, filter = "all", newWindow) {
        if (group.model === "hr.payslip.run" && group.res_id) {
            this.dropdown.close();
            this.action.doAction(
                {
                    type: "ir.actions.act_window",
                    res_model: group.model,
                    res_id: group.res_id,
                    views: [[false, "form"]],
                    target: "current",
                },
                { newWindow, clearBreadcrumbs: true }
            );
            return;
        }
        return super.openActivityGroup(...arguments);
    },
});
