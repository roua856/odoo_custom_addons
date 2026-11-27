from odoo import models, fields
from odoo.exceptions import UserError


class SavPaymentWizard(models.TransientModel):
    _name = 'sav.payment.wizard'
    _description = 'Record a Payment at Delivery'

    ticket_id = fields.Many2one('sav.ticket', string='Ticket', required=True)
    amount_due = fields.Float(string='Amount Due', related='ticket_id.amount_due')
    amount = fields.Float(string='Amount Received', required=True)
    method = fields.Selection([('cash', 'Cash'), ('card', 'Card (payment terminal)')],
                              string='Payment Method', default='cash', required=True)
    payment_date = fields.Date(string='Date', default=fields.Date.today, required=True)

    def action_confirm(self):
        """Register the payment on the invoice (delivery agent or receptionist)."""
        self.ensure_one()
        ticket = self.ticket_id
        ticket._require_role('delivery', 'receptionist')
        invoice = ticket.sudo().facture_id
        if not invoice or invoice.state != 'posted':
            raise UserError("The invoice must be confirmed before a payment can be recorded.")
        if invoice.payment_state in ('paid', 'in_payment'):
            raise UserError("This invoice is already paid.")
        if self.amount <= 0 or self.amount > invoice.amount_residual + 0.005:
            raise UserError("The amount must be between 0 and %.2f." % invoice.amount_residual)
        journal = self.env['account.journal'].sudo().search([
            ('type', '=', 'cash' if self.method == 'cash' else 'bank'),
            ('company_id', '=', invoice.company_id.id),
        ], limit=1)
        if not journal:
            raise UserError("No %s journal was found. Check Accounting > Configuration > Journals."
                            % ('cash' if self.method == 'cash' else 'bank'))
        register = self.env['account.payment.register'].sudo().with_context(
            active_model='account.move', active_ids=invoice.ids).create({
                'journal_id': journal.id,
                'amount': self.amount,
                'payment_date': self.payment_date,
            })
        register._create_payments()
        ticket.message_post(body="Payment of %.2f received (%s), recorded by %s." % (
            self.amount, 'cash' if self.method == 'cash' else 'card', self.env.user.name))
        return {'type': 'ir.actions.act_window_close'}
