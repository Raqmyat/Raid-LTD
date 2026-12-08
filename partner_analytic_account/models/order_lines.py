from odoo import api, models


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    @api.depends("order_id.partner_id", "product_id")
    def _compute_analytic_distribution(self):
        super()._compute_analytic_distribution()
        for line in self:
            partner = line.order_id.partner_id
            if partner and not line.display_type:
                line.analytic_distribution = partner._apply_analytic_account(
                    line.analytic_distribution, line.company_id)


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    @api.depends("order_id.partner_id", "product_id")
    def _compute_analytic_distribution(self):
        super()._compute_analytic_distribution()
        for line in self:
            partner = line.order_id.partner_id
            if partner and not line.display_type:
                line.analytic_distribution = partner._apply_analytic_account(
                    line.analytic_distribution, line.company_id)


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    @api.depends("partner_id", "product_id")
    def _compute_analytic_distribution(self):
        super()._compute_analytic_distribution()
        for line in self:
            move = line.move_id
            # Lines coming from an order keep the order's analytic
            if (line.display_type == "product"
                    and move.is_invoice(include_receipts=True)
                    and move.partner_id
                    and not line.sale_line_ids
                    and not line.purchase_line_id):
                line.analytic_distribution = move.partner_id._apply_analytic_account(
                    line.analytic_distribution, line.company_id)
