from odoo import fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    analytic_account_id = fields.Many2one(
        "account.analytic.account",
        string="Analytic Account",
        company_dependent=True,
    )

    def _apply_analytic_account(self, distribution, company):
        """Return distribution with the partner's account replacing
        any account of the same plan. Other plans are kept."""
        self.ensure_one()
        partner = self.with_company(company)
        account = (partner.analytic_account_id
                   or partner.commercial_partner_id.analytic_account_id).sudo()
        if not account:
            return distribution

        Account = self.env["account.analytic.account"].sudo()
        result = {}
        for key, percent in (distribution or {}).items():
            if key == "__update__":
                continue
            ids = [int(i) for i in key.split(",")]
            kept = Account.browse(ids).exists().filtered(
                lambda a: a.root_plan_id != account.root_plan_id)
            if kept:
                new_key = ",".join(str(i) for i in kept.ids)
                result[new_key] = result.get(new_key, 0) + percent
        result[str(account.id)] = 100
        return result
