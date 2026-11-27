from odoo import models, fields, api


class SavPiece(models.Model):
    _name = 'sav.piece'
    _description = 'Part Used'

    ticket_id = fields.Many2one('sav.ticket', string='Ticket',
                                required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', string='Part', required=True)
    quantite = fields.Float(string='Quantity', default=1.0)
    prix_unitaire = fields.Float(string='Unit Price')
    sous_total = fields.Float(string='Subtotal', compute='_compute_sous_total', store=True)

    @api.depends('quantite', 'prix_unitaire')
    def _compute_sous_total(self):
        for line in self:
            line.sous_total = line.quantite * line.prix_unitaire

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if self.product_id:
            self.prix_unitaire = self.product_id.lst_price
