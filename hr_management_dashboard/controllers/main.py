import json
import logging

from werkzeug.exceptions import InternalServerError

from odoo import http
from odoo.exceptions import UserError
from odoo.http import content_disposition, request
from odoo.tools import osutil

_logger = logging.getLogger(__name__)

XLSX_MIMETYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


class HrMgmtExportController(http.Controller):

    @http.route('/hr_mgmt/export/<string:fmt>', type='http', auth='user', methods=['POST'])
    def export(self, fmt, data, **kw):
        """Print (pdf) or Excel (xlsx) of any HR Reports screen. `data` = JSON report specification."""
        try:
            if fmt not in ('pdf', 'xlsx'):
                raise UserError(request.env._('Unknown export format.'))
            if hasattr(data, 'read'):
                data = data.read()
            spec = json.loads(data)
            spec['format'] = fmt

            Export = request.env['hr.mgmt.export']
            doc = Export.build_document(spec)
            if fmt == 'xlsx':
                content, mimetype, ext = Export.render_xlsx(doc), XLSX_MIMETYPE, '.xlsx'
            else:
                report = request.env.ref('hr_management_dashboard.action_report_hr_mgmt_generic')
                content, _report_type = report._render_qweb_pdf(
                    report.report_name, res_ids=None, data={'hrm_doc': doc})
                mimetype, ext = 'application/pdf', '.pdf'

            filename = osutil.clean_filename('%s%s' % (doc.get('title') or 'report', ext))
            _logger.info('User %s exported "%s" as %s', request.env.user.id, doc.get('title'), fmt)
            return request.make_response(content, headers=[
                ('Content-Type', mimetype),
                ('Content-Disposition', content_disposition(filename)),
            ])
        except Exception as exc:
            _logger.exception('HR report export failed')
            payload = json.dumps({
                'code': 0,
                'message': 'Odoo Server Error',
                'data': http.serialize_exception(exc),
            })
            raise InternalServerError(payload) from exc
