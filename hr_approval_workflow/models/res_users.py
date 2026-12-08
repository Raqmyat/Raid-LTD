from odoo import models

# Only the pay run group of the Activities menu is customised
APPROVAL_ACTIVITY_MODEL = 'hr.payslip.run'


class ResUsers(models.Model):
    _inherit = 'res.users'

    def _get_activity_groups(self):
        """The Activities menu opens the whole list of the model. For pay runs, restrict it to
        the pay runs that have an activity for the user, and give the record id when there is
        only one so the menu can open it directly."""
        groups = super()._get_activity_groups()
        for group in groups:
            if group.get('model') != APPROVAL_ACTIVITY_MODEL:
                continue
            activities = self.env['mail.activity'].sudo().search([
                ('user_id', '=', self.env.uid),
                ('res_model', '=', APPROVAL_ACTIVITY_MODEL),
            ])
            records = self.env[APPROVAL_ACTIVITY_MODEL].browse(activities.mapped('res_id')).exists()
            records = records._filtered_access('read')
            group['domain'] = list(group.get('domain') or []) + [('id', 'in', records.ids)]
            if len(records) == 1:
                group['res_id'] = records.id
        return groups
