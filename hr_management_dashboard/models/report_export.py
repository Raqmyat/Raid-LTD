"""Print (PDF) and Excel export for every report of the HR Reports app.

Every report (list, pivot, dashboard) is first converted into one neutral *document*:

    {'title': str, 'subtitle': str,
     'tables': [{'title': str,
                 'header_rows': [[{'t': str, 'span': int}, ...], ...],
                 'aligns': ['left' | 'right', ...],           # one per column
                 'rows': [{'kind': 'data' | 'group' | 'total', 'level': int,
                           'cells': [{'t': str, 'v': raw value, 'n': is_number}, ...]}, ...]}]}

and that document is rendered either to Excel (`render_xlsx`) or to PDF (QWeb report
`hr_management_dashboard.report_generic_doc`), so both outputs always show the same data.
"""
import io
import re
from collections import deque
from datetime import date, timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

# Only the models behind the HR Reports screens can be exported through this feature.
EXPORT_MODELS = {
    'hr.employee', 'hr.skill.report', 'hr.employee.data.issue', 'crm.client.contract',
    'hr.payslip.line', 'hr.payslip', 'hr.payslip.run', 'hr.payslip.billing.status',
    'hr.audit.log',
}
MAX_ROWS_XLSX = 100000
MAX_ROWS_PDF = 5000
SKIP_TYPES = ('binary', 'html', 'properties', 'json', 'one2many')
SUMMABLE_INTEGERS = {'headcount', 'actual_headcount'}      # integer columns that carry a footer total
NUMERIC_TYPES = ('float', 'monetary', 'integer')


# ---------------------------------------------------------------- pure helpers (no ORM)
def make_cell(text='', value=None, number=False):
    return {'t': text, 'v': text if value is None else value, 'n': number}


def number_cell(value, decimals=2):
    if decimals:
        text = '{:,.{d}f}'.format(value, d=decimals)
    else:
        text = '{:,}'.format(int(value))
    return make_cell(text, value, True)


def date_bucket(day, interval):
    """(sort key, label) of the group a date belongs to."""
    if interval == 'day':
        return day, day.strftime('%d %b %Y')
    if interval == 'week':
        start = day - timedelta(days=day.weekday())
        return start, 'W%02d %s' % (day.isocalendar()[1], day.isocalendar()[0])
    if interval == 'quarter':
        quarter = (day.month - 1) // 3 + 1
        return date(day.year, 3 * quarter - 2, 1), 'Q%s %s' % (quarter, day.year)
    if interval == 'year':
        return date(day.year, 1, 1), str(day.year)
    return date(day.year, day.month, 1), day.strftime('%B %Y')


def emit_group_rows(items, groups, level, rows, columns, group_key):
    """Append group header rows (with count + sums) and data rows to `rows`.

    items     list of (record, cells)
    groups    remaining group-by definitions [(field, interval), ...]
    columns   [{'name', 'type', ...}] (used to know which columns are summed)
    group_key callable(record, field, interval) -> (sort key, label)
    """
    if not groups:
        for _rec, cells in items:
            rows.append({'kind': 'data', 'level': level, 'cells': cells})
        return
    buckets = {}
    for rec, cells in items:
        sort_key, label = group_key(rec, *groups[0])
        buckets.setdefault((sort_key, label), []).append((rec, cells))
    for (_sort_key, label), sub in sorted(buckets.items(), key=lambda kv: kv[0][0]):
        rows.append({
            'kind': 'group', 'level': level,
            'cells': _summary_cells(sub, columns, '%s (%s)' % (label, len(sub))),
        })
        emit_group_rows(sub, groups[1:], level + 1, rows, columns, group_key)


def _is_summable(column):
    return column['type'] in ('float', 'monetary') or column['name'] in SUMMABLE_INTEGERS


def _summary_cells(items, columns, first_text):
    cells = [make_cell('') for _c in columns]
    for idx, column in enumerate(columns):
        if idx and _is_summable(column):
            total = sum(c[idx]['v'] for _r, c in items if c[idx]['n'])
            cells[idx] = number_cell(total, 0 if column['type'] == 'integer' else 2)
    cells[0] = make_cell(first_text)
    return cells


def pivot_to_table(data, title=''):
    """Convert the JSON of a pivot view (`model.exportData()`) into a document table.
    Same layout rules as the standard `/web/pivot/export_xlsx`."""
    measure_count = max(1, min(int(data.get('measure_count') or 1), 1000))
    header_rows = []
    x, carry = 1, deque()

    def flush(cells):
        nonlocal x
        while carry and carry[0]['x'] == x:
            cell = carry.popleft()
            cells.append({'t': '', 'span': measure_count})
            if cell['height'] > 1:
                carry.append({'x': x, 'height': cell['height'] - 1})
            x += measure_count

    for header_row in data.get('col_group_headers') or []:
        cells = [{'t': '', 'span': 1}]
        for header in header_row:
            flush(cells)
            width = max(1, min(int(header.get('width') or 1), 1000))
            cells.append({'t': str(header.get('title') or ''), 'span': width})
            if (header.get('height') or 1) > 1:
                carry.append({'x': x, 'height': header['height'] - 1})
            x += width
        flush(cells)
        header_rows.append(cells)
        x = 1

    measures = data.get('measure_headers') or []
    if measures:
        header_rows.append([{'t': '', 'span': 1}] + [
            {'t': str(m.get('title') or ''), 'span': 1} for m in measures])

    rows = []
    for row in data.get('rows') or []:
        values = row.get('values') or []
        first = ('\u00a0' * 4 * int(row.get('indent') or 0)) + str(row.get('title') or '')
        cells = [make_cell(first)]
        for val in values:
            raw = val.get('value')
            if isinstance(raw, bool) or raw is None:
                cells.append(make_cell('' if raw is None else str(raw)))
            elif isinstance(raw, (int, float)):
                cells.append(number_cell(raw, 0 if float(raw).is_integer() else 2))
            else:
                cells.append(make_cell(str(raw)))
        bold = bool(values and values[0].get('is_bold'))
        rows.append({'kind': 'group' if bold else 'data', 'level': 0, 'cells': cells})

    ncols = 1 + (len(measures) or (len(rows[0]['cells']) - 1 if rows else 0))
    return {
        'title': title, 'header_rows': header_rows,
        'aligns': ['left'] + ['right'] * (ncols - 1), 'rows': rows,
    }


def render_xlsx(doc):
    """Render a document to the bytes of an .xlsx file (all tables stacked on one sheet)."""
    import xlsxwriter  # noqa: PLC0415

    output = io.BytesIO()
    workbook = xlsxwriter.Workbook(output, {'in_memory': True})
    sheet_name = re.sub(r'[\[\]:*?/\\]', ' ', doc.get('title') or 'Report').strip()[:31] or 'Report'
    sheet = workbook.add_worksheet(sheet_name)

    cache = {}

    def fmt(**props):
        key = tuple(sorted(props.items()))
        if key not in cache:
            cache[key] = workbook.add_format(props)
        return cache[key]

    group_fill = ['#D9E2F3', '#E9EEF7', '#F3F6FB', '#F8FAFD']
    widths = {}

    def track(col, text):
        longest = max((len(line) for line in str(text).split('\n')), default=0)
        widths[col] = max(widths.get(col, 10), min(longest + 2, 60))

    row_no = 0
    sheet.write(row_no, 0, doc.get('title') or '', fmt(bold=True, font_size=14))
    row_no += 1
    if doc.get('subtitle'):
        sheet.write(row_no, 0, doc['subtitle'], fmt(italic=True, font_color='#6c757d'))
        row_no += 1
    row_no += 1

    single = len(doc.get('tables') or []) == 1
    for table in doc.get('tables') or []:
        if table.get('title'):
            sheet.write(row_no, 0, table['title'], fmt(bold=True, font_size=12))
            row_no += 1
        header_fmt = fmt(bold=True, bg_color='#1F4E78', font_color='#FFFFFF', border=1,
                         align='center', valign='vcenter', text_wrap=True)
        first_header = row_no
        for header_row in table.get('header_rows') or []:
            col = 0
            for cell in header_row:
                span = max(1, cell.get('span') or 1)
                if span > 1:
                    sheet.merge_range(row_no, col, row_no, col + span - 1, cell['t'], header_fmt)
                else:
                    sheet.write(row_no, col, cell['t'], header_fmt)
                track(col, cell['t'] if span == 1 else '')
                col += span
            row_no += 1
        if single:
            sheet.freeze_panes(row_no, 0)
            sheet.repeat_rows(first_header, row_no - 1)
        aligns = table.get('aligns') or []
        for row in table.get('rows') or []:
            kind, level = row['kind'], row['level']
            for col, cell in enumerate(row['cells']):
                props = {'border': 1, 'valign': 'top'}
                if kind in ('group', 'total'):
                    props.update(bold=True, bg_color=group_fill[min(level, 3)] if kind == 'group' else '#BDD7EE')
                if cell['n']:
                    props['num_format'] = '#,##0.00' if isinstance(cell['v'], float) and not float(cell['v']).is_integer() \
                        else '#,##0'
                    props['align'] = 'right'
                else:
                    props['text_wrap'] = True
                    if col == 0 and level:
                        props['indent'] = min(level, 8)
                    if col < len(aligns) and aligns[col] == 'right':
                        props['align'] = 'right'
                if cell['n']:
                    sheet.write_number(row_no, col, cell['v'], fmt(**props))
                else:
                    sheet.write_string(row_no, col, str(cell['t']), fmt(**props))
                track(col, cell['t'])
            row_no += 1
        row_no += 1

    for col, width in widths.items():
        sheet.set_column(col, col, width)
    sheet.set_landscape()
    sheet.set_paper(9)
    sheet.fit_to_pages(1, 0)
    workbook.close()
    return output.getvalue()


# ---------------------------------------------------------------- the model
class HrMgmtExport(models.AbstractModel):
    _name = 'hr.mgmt.export'
    _description = 'HR Reports: print / Excel export'

    # ------------------------------------------------------------ entry point
    @api.model
    def build_document(self, spec):
        if not self.env.user.has_group('hr_management_dashboard.group_hr_reports_user'):
            raise AccessError(self.env._('You do not have the HR Reports access right.'))
        kind = spec.get('kind')
        if kind == 'list':
            return self._doc_list(spec)
        if kind == 'pivot':
            return self._doc_pivot(spec)
        if kind == 'employee_status':
            return self._doc_employee_status(spec)
        if kind == 'issues':
            return self._doc_issues()
        raise UserError(self.env._('Unknown report type.'))

    @api.model
    def render_xlsx(self, doc):
        return render_xlsx(doc)

    @api.model
    def _subtitle(self, *extra):
        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        parts = [self.env._('Printed on %s', now.strftime('%Y-%m-%d %H:%M')),
                 self.env._('by %s', self.env.user.name),
                 ', '.join(self.env.companies.mapped('name'))]
        parts.extend(e for e in extra if e)
        return '  |  '.join(p for p in parts if p)

    # ------------------------------------------------------------ list reports
    @api.model
    def _doc_list(self, spec):
        model = spec.get('model')
        if model not in EXPORT_MODELS:
            raise AccessError(self.env._('This report cannot be exported.'))
        ctx = {k: v for k, v in (spec.get('context') or {}).items()
               if k in ('lang', 'tz', 'allowed_company_ids', 'active_test') and v}
        Model = self.env[model].with_context(**ctx)
        Model.check_access('read')

        requested = [f for f in (spec.get('fields') or []) if f.get('name')]
        info = Model.fields_get([f['name'] for f in requested], attributes=['string', 'type'])
        columns = []
        for f in requested:
            meta = info.get(f['name'])
            if meta and meta['type'] not in SKIP_TYPES:
                columns.append({'name': f['name'], 'type': meta['type'],
                                'label': (f.get('label') or meta['string'] or f['name']).strip()})
        if not columns:
            raise UserError(self.env._('Nothing to export: the report has no visible column.'))

        order = ', '.join(
            '%s %s' % (o['name'], 'asc' if o.get('asc', True) else 'desc')
            for o in (spec.get('order') or [])
            if o.get('name') in Model._fields and Model._fields[o['name']].store) or None
        limit = MAX_ROWS_PDF if spec.get('format') == 'pdf' else MAX_ROWS_XLSX
        ids = spec.get('ids')
        domain = [('id', 'in', ids)] if ids else (spec.get('domain') or [])
        records = Model.search(domain, order=order, limit=limit + 1)
        if len(records) > limit:
            raise UserError(self.env._(
                'Too many records for this export (more than %s). Please filter the report first.', limit))

        groups = []
        for item in spec.get('groupby') or []:
            fname, _sep, interval = str(item).partition(':')
            if fname in Model._fields and Model._fields[fname].store:
                groups.append((fname, interval))

        selections = {
            c['name']: dict(Model._fields[c['name']]._description_selection(self.env))
            for c in columns if c['type'] == 'selection'}
        items = [(rec, [self._format_cell(rec, c, selections) for c in columns]) for rec in records]

        rows = []
        emit_group_rows(items, groups, 0, rows, columns, self._group_key)

        sum_idx = [i for i, c in enumerate(columns) if _is_summable(c)]
        if sum_idx and items:
            rows.append({'kind': 'total', 'level': 0,
                         'cells': _summary_cells(items, columns, self.env._('Total (%s)', len(items)))})

        title = (spec.get('title') or Model._description or model).strip()
        grouped_by = ' > '.join(Model._fields[g].string for g, _i in groups)
        subtitle = self._subtitle(
            self.env._('%s records', len(records)),
            self.env._('Grouped by: %s', grouped_by) if grouped_by else '')
        return {
            'title': title, 'subtitle': subtitle,
            'tables': [{
                'title': '',
                'header_rows': [[{'t': c['label'], 'span': 1} for c in columns]],
                'aligns': ['right' if c['type'] in NUMERIC_TYPES else 'left' for c in columns],
                'rows': rows,
            }],
        }

    @api.model
    def _format_cell(self, rec, column, selections):
        name, ftype = column['name'], column['type']
        value = rec[name]
        if ftype == 'many2one':
            return make_cell(value.display_name or '')
        if ftype in ('many2many', 'one2many'):
            return make_cell(', '.join(value.mapped('display_name')))
        if ftype == 'selection':
            return make_cell(selections[name].get(value, value) or '')
        if ftype == 'boolean':
            return make_cell(self.env._('Yes') if value else self.env._('No'))
        if ftype == 'datetime':
            return make_cell(
                fields.Datetime.context_timestamp(rec, value).strftime('%Y-%m-%d %H:%M') if value else '')
        if ftype == 'date':
            return make_cell(value.strftime('%Y-%m-%d') if value else '')
        if ftype in ('float', 'monetary'):
            return number_cell(value or 0.0, 2)
        if ftype == 'integer':
            return number_cell(value or 0, 0)
        return make_cell(str(value) if value else '')

    @api.model
    def _group_key(self, rec, fname, interval):
        """(sort key, label) of the group `rec` belongs to for the group-by field `fname`."""
        field = rec._fields[fname]
        value = rec[fname]
        none = self.env._('None')
        if field.type == 'many2one':
            return ((0, value.display_name.casefold()), value.display_name) if value else ((1, ''), none)
        if field.type == 'selection':
            options = [k for k, _v in field._description_selection(self.env)]
            labels = dict(field._description_selection(self.env))
            if value in options:
                return (0, options.index(value)), labels[value]
            return (1, 0), none
        if field.type in ('date', 'datetime'):
            if not value:
                return (1, date.max), none
            day = fields.Datetime.context_timestamp(rec, value).date() if field.type == 'datetime' else value
            key, label = date_bucket(day, interval or 'month')
            return (0, key), label
        if field.type == 'boolean':
            return (0, 0 if value else 1), self.env._('Yes') if value else self.env._('No')
        if field.type in ('integer', 'float', 'monetary'):
            return (0, value or 0), str(value or 0)
        return ((0, str(value).casefold()), str(value)) if value else ((1, ''), none)

    # ------------------------------------------------------------ pivot
    @api.model
    def _doc_pivot(self, spec):
        data = spec.get('table')
        if not data:
            raise UserError(self.env._('No data to export'))
        if len(data.get('rows') or []) > MAX_ROWS_PDF:
            raise UserError(self.env._('Too many rows for this export. Please filter the report first.'))
        title = str(data.get('title') or self.env._('Pivot'))
        return {
            'title': title,
            'subtitle': self._subtitle(),
            'tables': [pivot_to_table(data)],
        }

    # ------------------------------------------------------------ dashboards
    @api.model
    def _simple_table(self, title, headers, rows):
        """rows: [(label, count)] or [(label, count, kind, level)]"""
        out = []
        for row in rows:
            label, count = row[0], row[1]
            kind, level = (row[2], row[3]) if len(row) > 2 else ('data', 0)
            out.append({'kind': kind, 'level': level,
                        'cells': [make_cell(label), number_cell(count, 0)]})
        return {
            'title': title,
            'header_rows': [[{'t': h, 'span': 1} for h in headers]],
            'aligns': ['left', 'right'],
            'rows': out,
        }

    @api.model
    def _doc_employee_status(self, spec):
        _ = self.env._
        months = int(spec.get('months') or 12)
        data = self.env['hr.mgmt.dashboard'].get_employee_status(months=months)
        head = [_('Item'), _('Count')]
        company_rows = []
        for company in data['companies']:
            company_rows.append((company['name'], company['total'], 'group', 0))
            company_rows.extend((dep['name'], dep['count'], 'data', 1) for dep in company['departments'])
        tables = [
            self._simple_table(_('Summary'), head, [
                (_('Total Employees'), data['total']),
                (_('With ID (Identification No)'), data['with_id']),
                (_('Without ID'), data['without_id'])]),
            self._simple_table(_('ID, Visa & Contract Alerts'), head,
                               [(a['label'], a['count']) for a in data['alerts']]),
            self._simple_table(_('Employees by Company & Department'),
                               [_('Company / Department'), _('Employees')], company_rows),
            self._simple_table(_('New Employees per Month (last %s months)', len(data['months'])),
                               [_('Month'), _('New Employees')],
                               [(m['label'], m['count']) for m in data['months']]),
        ]
        return {'title': _('Employee Status Report'), 'subtitle': self._subtitle(), 'tables': tables}

    @api.model
    def _doc_issues(self):
        _ = self.env._
        data = self.env['hr.mgmt.dashboard'].get_issues()
        head = [_('Item'), _('Count')]
        tables = [
            self._simple_table(section['title'], head, [(i['label'], i['count']) for i in section['items']])
            for section in data['sections']]
        note = _('"Overdue" = pending longer than %s days', data['overdue_days'])
        return {'title': _('Issues & Pending Tasks'), 'subtitle': self._subtitle(note), 'tables': tables}


class ReportHrMgmtGeneric(models.AbstractModel):
    """Data provider of the QWeb report `hr_management_dashboard.report_generic_doc`."""
    _name = 'report.hr_management_dashboard.report_generic_doc'
    _description = 'HR Reports: generic print document'

    @api.model
    def _get_report_values(self, docids, data=None):
        return {'hrm_doc': (data or {}).get('hrm_doc') or {}}
