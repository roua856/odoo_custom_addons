from odoo import models, fields


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    sav_ticket_id = fields.Many2one('sav.ticket', string='SAV Ticket', copy=False)
