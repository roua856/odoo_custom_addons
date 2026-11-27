from odoo import models, fields


SAV_GROUPS = ('sav_workshop.group_sav_receptionist,sav_workshop.group_sav_technician,'
              'sav_workshop.group_sav_delivery')


class ResPartner(models.Model):
    _inherit = 'res.partner'

    sav_ticket_ids = fields.One2many('sav.ticket', 'client_id', string='SAV Tickets',
                                     groups=SAV_GROUPS)
    sav_ticket_count = fields.Integer(string='SAV Tickets', compute='_compute_sav_ticket_count')
    sav_unpaid_total = fields.Float(string='Unpaid Amount', compute='_compute_sav_unpaid_total')
    sav_at_risk = fields.Boolean(string='At Risk', compute='_compute_sav_unpaid_total')

    def _compute_sav_ticket_count(self):
        for partner in self:
            partner.sav_ticket_count = len(partner.sudo().sav_ticket_ids)

    def _compute_sav_unpaid_total(self):
        limit = float(self.env['ir.config_parameter'].sudo()
                      .get_param('sav_workshop.unpaid_limit', 0))
        for partner in self:
            invoices = self.env['account.move'].sudo().search([
                ('move_type', '=', 'out_invoice'),
                ('state', '=', 'posted'),
                ('payment_state', 'in', ('not_paid', 'partial')),
                ('commercial_partner_id', '=', partner.commercial_partner_id.id),
            ])
            total = sum(invoices.mapped('amount_residual_signed'))
            partner.sav_unpaid_total = total
            partner.sav_at_risk = total > limit

    def action_view_sav_tickets(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'SAV Tickets',
            'res_model': 'sav.ticket',
            'view_mode': 'kanban,list,form',
            'domain': [('client_id', '=', self.id)],
            'context': {'default_client_id': self.id},
        }
