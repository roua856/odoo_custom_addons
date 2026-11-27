from odoo import models, api
from odoo.exceptions import UserError, ValidationError


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    @api.onchange('partner_id')
    def _onchange_partner_sav_risk(self):
        partner = self.partner_id.commercial_partner_id
        if partner and partner.sav_at_risk:
            return {'warning': {
                'title': 'Unpaid invoices',
                'message': "%s has %.2f unpaid. This quote cannot be confirmed "
                           "until the invoices are paid." % (partner.name, partner.sav_unpaid_total),
            }}

    def action_confirm(self):
        for order in self:
            partner = order.partner_id.commercial_partner_id
            if partner.sav_at_risk:
                raise UserError(
                    "Cannot confirm this quote: %s has %.2f in unpaid invoices."
                    % (partner.name, partner.sav_unpaid_total))
        return super().action_confirm()

    def _check_cart_is_ready_to_be_paid(self):
        """E-commerce: refuse the payment BEFORE it is taken if the customer has unpaid invoices."""
        for order in self:
            partner = order.partner_id.commercial_partner_id
            if partner.sav_at_risk:
                raise ValidationError(
                    "You cannot place an order online: you have %.2f in unpaid invoices. "
                    "Please settle them first or contact our workshop."
                    % partner.sav_unpaid_total)
        return super()._check_cart_is_ready_to_be_paid()
