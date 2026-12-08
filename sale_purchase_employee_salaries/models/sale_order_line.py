# -*- coding: utf-8 -*-
from odoo import api, fields, models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    employee_id = fields.Many2one(
        'hr.employee',
        string='Employee',
        help='الموظف المرتبط بالبند ده (اختياري، ممكن يتستخدم في أي أمر بيع مش بس المرتبات).',
    )

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.order_id._sync_combo_employee()
        return lines

    def write(self, vals):
        res = super().write(vals)
        if 'employee_id' in vals:
            # موظف سطر الكومبو بينزل على مكوناته (حتى لو اتمسح)
            for line in self:
                items = line.linked_line_ids.filtered('combo_item_id')
                if items:
                    items.write({'employee_id': vals['employee_id']})
        return res

    def _is_salary_values_line(self):
        """أعمدة الرولز تتطبع مرة واحدة بس للكومبو (على أول مكوّن)."""
        self.ensure_one()
        if not self.combo_item_id or not self.linked_line_id:
            return True
        return self == self.linked_line_id.linked_line_ids.filtered('combo_item_id')[:1]

    def _prepare_invoice_line(self, **optional_values):
        """توريث الموظف تلقائيًا من بند أمر البيع لبند الفاتورة عند الفوترة."""
        vals = super()._prepare_invoice_line(**optional_values)
        employee = self.employee_id
        if not employee and self.combo_item_id:
            employee = self.linked_line_id.employee_id
        if employee:
            vals['employee_id'] = employee.id
        return vals
