from odoo import models, fields, api


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    sav_ticket_ids = fields.One2many(
        'sav.ticket', 'technicien_id', string='SAV Tickets',
        groups='sav_workshop.group_sav_receptionist,sav_workshop.group_sav_technician,'
               'sav_workshop.group_sav_delivery')
    sav_open_count = fields.Integer(string='Open Tickets', compute='_compute_sav_open_count')
    sav_overloaded = fields.Boolean(string='Overloaded', compute='_compute_sav_open_count')

    def _sav_max_open_tickets(self):
        """Workload limit, editable in Settings > Technical > System Parameters."""
        return int(self.env['ir.config_parameter'].sudo()
                   .get_param('sav_workshop.max_open_tickets', 5))

    @api.depends('sav_ticket_ids.etat')
    def _compute_sav_open_count(self):
        limit = self._sav_max_open_tickets()
        for emp in self:
            count = len(emp.sudo().sav_ticket_ids.filtered(
                lambda t: t.etat in ('diagnostic', 'devis', 'en_reparation')))
            emp.sav_open_count = count
            emp.sav_overloaded = count >= limit

    def action_view_sav_tickets(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'SAV Tickets',
            'res_model': 'sav.ticket',
            'view_mode': 'kanban,list,form',
            'domain': [('technicien_id', '=', self.id)],
            'context': {'default_technicien_id': self.id},
        }
